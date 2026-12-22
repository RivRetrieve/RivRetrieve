# Italy (Tuscany, SIR `it_sir`): Step 4 — Retrieval behavior

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1517 (this vision designates `#1517` for completion once all Step 4 public and private deliverables, verification gates, and PR merges succeed; publishing this vision leaves `#1517` open)
- **Parent Program:** https://github.com/RivRetrieve/RivRetrieve/issues/361 (tracked in `#870`, which stays `- [ ] 🚧` until Step 8 merges to `main`)
- **Target branches:** `RivRetrieve/RivRetrieve` → **`port/it-sir`** (never `main`); `RivRetrieve/verification-evidence` → **`main`**
- **Prior completed Efforts:**
  - Step 1 (`#1514`, closed): `planning/visions/2026-12-21-it-sir-source-scope-and-access.md` (`62aa127e`), collection `it_sir-access-2026-12-21-v1` (release `491730586`).
  - Step 2 (`#1515`, closed): `planning/visions/2026-12-21-it-sir-station-catalogue-and-metadata.md` (`fc275299`), public PR `#1539` (`3dd910b6`), private PR `RivRetrieve/verification-evidence#288` (`f0bde552`, collections `it_sir-catalogue-2026-12-21-v1` release `491862345` and `it_sir-catalogue-native-2026-12-21-v2` release `491921833`).
  - Step 3 (`#1516`, closed): `planning/visions/2026-12-22-it-sir-series-identity-and-physical-meaning.md` (`6d8470a8`), public PR `#1563` (`006db2f2`, preserving `e0c322f6` and `a1fe2588`), private PR `RivRetrieve/verification-evidence#295` (`94d080b3`, collection `it_sir-series-2026-12-22-v1` release `492660765`).

---

## 1. Desired outcome and why it matters

Steps 2 and 3 delivered `it_sir`'s Format v4 station catalogue (`223` river stations, `370` station-product pairs across `discharge_daily`, `stage_daily`, and `stage_daily_historical`), its pure `PhysicalFacts` / `SourceIdentity` contract (`series.py`), and its `it_sir.quality` observation-annotation schema (`annotations.py`), while remaining `CatalogueOnly`.

Step 4 builds and verifies `it_sir`'s live observation acquisition and parsing contract (`config.py`, `fetch.py`, `parse.py`) without silently losing data, fabricating coverage over unprinted/lagging intervals, or coercing server errors into empty answers. Keeping `declaration.py` at `CatalogueOnly()` during Step 4 isolates acquisition and parsing behavior from Step 5 (`#1518`) public `LiveStages` integration.

---

## 2. Empirical SIR `archivio/download.php` findings

Auditing all `15` retained HTTP-200 `archivio/download.php` CSVs from Steps 1–3 plus read-only boundary probes on `https://www.sir.toscana.it/archivio/download.php` established:

1. **Unwindowed whole-record endpoint:**
   - Route: `GET https://www.sir.toscana.it/archivio/download.php?IDST={idro_p|idro_l|idro_h12}&IDS={station_id}` where all `223` kept SIR station IDs strictly match `^TOS\d{8}$`.
   - Server-side date/year query parameters are ignored: `?IDST=idro_p&IDS=TOS01004005&ANNO=2024` returned the exact byte-identical whole-record CSV (`36,342 B`, `1,847` lines, `01/01/2006`–`31/12/2025`, SHA-256 prefix `cd21330a3cf2`) as the unparameterized download.
2. **Wire format and HTTP response headers:**
   - All `15` HTTP-200 CSVs return `Content-Type: text/csv; charset=UTF-8`, `Content-Disposition: attachment; filename={port|liv|oss_idro}_{IDS}.csv`, `Cache-Control: must-revalidate, post-check=0, pre-check=0`, with no `ETag` and no `Last-Modified`.
   - Every valid CSV is strict UTF-8 (no BOM), CRLF-terminated, with a uniform `20`-line preamble (`"Stazione"`, `"Codice"`, `"Comune"`, `"Provincia"`, `"GB [m]"`, `"WGS84 [°]"`, `"Quota [m]"`, blank line, `12`-line format and `Tipo Dato` legend), followed on line `20` (0-indexed) by the table header:
     - `idro_p`: `"gg/mm/aaaa";"Portata [mc/s]";"Tipo Dato"`
     - `idro_l` and `idro_h12`: `"gg/mm/aaaa";"Livello [m]";"Tipo Dato"`
   - Data rows across all `15` witnesses have strictly `3` semicolon-delimited columns, sorted unique `DD/MM/YYYY` calendar dates, decimal commas, and zero trailing non-data lines.
3. **Observed boundary responses:**
   - **Invalid station ID (`TOS99999999`):** `HTTP 500`, `0 B`, `Content-Type: text/html; charset=utf-8`.
   - **Invalid `IDST` (`idro_invalid`):** `HTTP 200`, `0 B`, `Content-Type: text/html; charset=utf-8`.
   - **Valid station lacking a product (`TOS10004860` `idro_h12`, `TOS10005950` `idro_l`) or `hysto=0` (`TOS03004423` `idro_l`):** `HTTP 200`, `907 B`, valid `21`-line header-only CSV with blank `"Stazione";""`, echoed `"Codice";"<IDS>"`, valid column header, and `0` data rows.
   - **Listed product with zero rows (`TOS02004029` `idro_h12`):** `HTTP 200`, `942 B`, valid `21`-line header-only CSV with populated `"Stazione";"Seravezza 2"`, `"Codice";"TOS02004029"`, valid column header, and `0` data rows.
   - **Discontinuous records, pre-validated lag, and anomalous rows:** Automatic series lag behind present by ~2–3 months with `P` (*dato prevalidato soggetto ad eventuali modifiche*, revisable to `V`); some series omit multi-year spans (e.g., `TOS01004005` `idro_p` publishes `2006` and `2022–2025`, omitting `2007–2021`); real CSVs include blank flags `""` on measured rows, legacy `'A'` on empty rows (`TOS10005700_idro_p`), and anomalous `value;@` rows on both `idro_l` (`TOS01004005`: `10/12/2008;0,00;@`, `09/01/2010;0,13;@`) and `idro_p` (`TOS01004411`: `10/03/2014;21,496;@`).

---

## 3. Settled decisions

### 3.1 Runtime configuration and windowing (`config.py`)

- **Route coordinates & station ID validation:** Define `ItSirRouteCoordinates(product_id, native_id)` validating against `SERIES_SPECS_BY_PRODUCT` (`discharge_daily` ↔ `idro_p`, `stage_daily` ↔ `idro_l`, `stage_daily_historical` ↔ `idro_h12`), and `validate_station_id(station_id)` enforcing strict `^TOS\d{8}$` (raising `FatalContractError` otherwise).
- **Provider configuration:**
  - `ProviderConfig.zone = ZoneValue("unknown")` (matching Step 3 `time_zone=SOURCE_SILENT`).
  - `ProductConfig`: `unit=Unit.M3_S` for `discharge_daily`, `Unit.M` for `stage_daily` and `stage_daily_historical`; `semantics=UnknownTemporalSupport()` (because river `day_definition` and `label_time` are `SOURCE_SILENT`/`None`).
  - **`ProviderConfig.cache = None`**: no silent hidden caching of mutable `P` pre-validated records (matching `se_smhi`, `co_ideam`, and `bg_nimh`).
- **Source-fixed window declaration:**
  - Declare `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE, fetch_padding=timedelta(0))` for all three products so the shared engine issues one whole-record GET per `(station, product)` without unnecessary window expansion, then clips client-side on `ClippingAxis.CALENDAR_DATE`.

### 3.2 Request planning and operating policy (`fetch.py`)

- Implement `ItSirRequestPlanner` following the `SourceRequestPlanner` contract (`plan_lookups` returns `()`; `plan_observations` emits one `PlannedObservationRequest` per `(station, product)` consumer need, rejecting unexpected non-empty `need.rendered`).
- Use `service_id = "it_sir.portal"` (matching `declaration.py`'s existing conservative sequential `1.25 s` / `max_in_flight=1` recommendation; `"observations"` will be added to `it_sir.portal.operations` in Step 5 when `declaration.py` promotes to `LiveStages`).
- URL builder: `https://www.sir.toscana.it/archivio/download.php?IDST={native_id}&IDS={station_id}` with ordinary CSV `Accept` headers.
- Do **not** add `response_meanings` coercing `HTTP 500` to `NO_OBSERVATIONS`: **`HTTP 500` stays `OutcomeStatus.FAILED`** (both invalid station IDs and transient PHP/server errors emit `HTTP 500`, so suppressing it would silently mask server failures).
- Populate `failure_targets` via `failure_targets_for_consumers((need,))` (or `(reuse_known_series(source_series(need.station, str(need.product)), need.known_series),)` so catalogue-known series/fact IDs are retained) so per-series transport failures remain isolated without tainting sibling stations/products.

### 3.3 Parsing, boundary classification, clipping, and annotations (`parse.py`)

Build `parse(payload, provider_config) -> ParsedSeries` using the columnar Polars pattern (reusing `series.py` via `reuse_known_series(source_series(station, product_id), payload.known_series)` and `annotations.py`'s `IT_SIR_QUALITY_SCHEMA` / `ObservationAnnotationTable.from_slot_rows`):

1. **Strict structural validation (`UnsupportedSourceStructureError` → `OutcomeStatus.FAILED` with `source.unsupported_structure`):**
   - Reject `0`-byte responses (including `invalid_idst` `0`-byte HTML), non-UTF-8 payloads, missing/mismatched `"Codice";"<station_id>"` preamble line, missing/mismatched `"gg/mm/aaaa";"<expected_col>";"Tipo Dato"` table header, non-`3`-column data lines, non-strict `DD/MM/YYYY` calendar dates (`^\d{2}/\d{2}/\d{4}$`), duplicate or out-of-order calendar dates, and non-numeric or non-finite values on any non-`@` row with a non-empty value cell.
2. **Valid header-only (`0`-row) CSV responses (`907 B` blank-preamble and `942 B` populated-preamble):**
   - Emit **`OutcomeStatus.UNRESOLVED` + `InventoryCompleteness.INCOMPLETE`** over `fetch_window` with an explicit reason (distinguishing blank-preamble unlisted/empty vs populated-preamble zero-row CSV), zero observation rows, and empty annotations. Never claim `OutcomeStatus.EMPTY` + `COMPLETE` on a `0`-row CSV.
3. **Populated CSVs (at least one calendar-date row, measured or unmeasured):**
   - Follow Step 3's settled row classification rules (Section 3.2 of `2026-12-22-it-sir-series-identity-and-physical-meaning.md`):
     - Non-empty numeric value with `Tipo Dato != "@"` → measured row (`time` at `00:00:00`, `time_zone="unknown"`, finite float, `tipo_dato=trimmed or None`).
     - Empty value (`;;@`, `;;A`, `;;`) or anomalous `value;@` (`@` takes precedence) → excluded from numeric rows and recorded as an unmeasured slot (`measured=False`, `tipo_dato=trimmed or None`).
   - **Archive span bounds:** Derive `first_row_date` and `last_row_date` from **all** calendar-date rows in the CSV (including `@`/`A` unmeasured rows), forming `covered_end = datetime.combine(last_row_date, time.max)` and `first_obs_start = datetime.combine(first_row_date, time.min)`.
   - **Clipping:** Clip **both** measured rows and `it_sir.quality` slot annotations (measured + unmeasured) to `[window.start, window.end]` (`time_zone="unknown"`), constructing `ObservationAnnotationTable.from_slot_rows` aligned to the clipped measured rows (emit `AnnotationBundle.empty()` only when zero clipped *slots* fall in `window`, so unmeasured-only windows still emit their `it_sir.quality` unmeasured-slot table).
   - **Outcomes and inventory:**
     - If `covered_end < window.start` (requested window starts strictly after `last_row_date`): emit **`OutcomeStatus.UNRESOLVED` + `InventoryCompleteness.INCOMPLETE`** only (empty rows and empty annotations).
     - Otherwise, set `covered_start = min(window.start, first_obs_start)` and `covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=TimeAxis.NATIVE)`:
       - Emit `InventorySnapshot(completeness=InventoryCompleteness.COMPLETE, window=covered_window, ...)`.
       - Emit primary interval `RetrievalOutcome(window=covered_window, status=OutcomeStatus.SUCCESS if measured_rows else OutcomeStatus.EMPTY, coverage="interval", ...)` — covering pre-record dates, internal multi-year gaps (e.g., `2007–2021` at `TOS01004005` `idro_p`), and unmeasured-only windows (which return `EMPTY` + `COMPLETE` alongside their clipped `it_sir.quality` unmeasured slots).
       - If `window.end > covered_end`, emit a second **`OutcomeStatus.UNRESOLVED`** outcome for `[max(window.start, next_day_start), window.end]` documenting that the requested interval extends beyond SIR's latest published archive row.
   - Ensure `source_unit` on native `Rows` (`RowsSchema`) uses `"mc/s"` for `discharge_daily` and `"m"` for stage products (`fact.source_unit.value`), matching `PhysicalFacts` and `SourceUnitCodeDefinition`.

### 3.4 Bounded Step 4 private evidence and tests

- **Private (`RivRetrieve/verification-evidence`, targeting `main`):**
  - Capture, publish, and fetch-verify a small bounded Step 4 retrieval collection **`it_sir-retrieval-2026-12-22-v1`** (polite serial `>= 1.25 s`, `User-Agent: RivRetrieve`, zero `Set-Cookie` retained) containing boundary witnesses not already in Steps 1–3:
    - `?IDST=idro_p&IDS=TOS01004005&ANNO=2024` (proving server ignores date/year parameters);
    - `?IDST=idro_invalid&IDS=TOS01004005` (`HTTP 200`, `0 B` HTML);
    - `?IDST=idro_l&IDS=TOS10005950` (`HTTP 200`, `907 B` blank-preamble empty CSV on a kept station lacking `idro_l`).
  - Register `it_sir-retrieval-2026-12-22-v1` in `inventory/collections.json` and bind Step 1/2/3/4 retained `download.php` responses under `maintenance/observations/it_sir/retrieval` in `archive/test_bindings.py`.
  - Add `tests/source/test_it_sir_retrieval.py` (certifying `parse()` and `ItSirRequestPlanner` directly against retained SIR CSVs and boundary captures: populated `idro_p`/`idro_l`/`idro_h12`, discontinuous `2007–2021` gap, post-tail `UNRESOLVED`, `value;@` on both `TOS01004005_idro_l` and `TOS01004411_idro_p`, legacy `'A'` rows on `TOS10005700_idro_p`, blank `""` flags, `907 B` & `942 B` header-only `UNRESOLVED`, `0`-byte `invalid_idst` `FAILED`, and `&ANNO=2024` byte parity).
  - Extend `research/it-sir-source-access.md` with Section 9 (*Step 4: Retrieval behavior and boundary evidence (`#1517`)*).
- **Public (`RivRetrieve/RivRetrieve`, targeting `port/it-sir`):**
  - Add `src/rivretrieve/_internal/providers/it_sir/config.py`, `fetch.py`, and `parse.py`.
  - Keep `src/rivretrieve/_internal/providers/it_sir/declaration.py` at **`CatalogueOnly()`** (no `LiveStages` yet).
  - Add `tests/test_it_sir_retrieval.py` (unit and edge-case tests covering planner, URL/ID validation, `WindowGranularity("none")`, `cache=None`, header-only `907 B`/`942 B` `UNRESOLVED`, HTTP 500 failure isolation, discontinuous gaps, post-tail `UNRESOLVED`, unmeasured-only windows/CSVs, `value;@` precedence, legacy `'A'`, blank `""`, `time_zone="unknown"`, and every `UnsupportedSourceStructureError` failure mode) and `tests/test_it_sir_retrieval_recorded.py` (`@pytest.mark.governing` replay suite against `maintenance/observations/it_sir/retrieval`).

---

## 4. Scope boundaries and explicit exclusions

- **In scope:** Step 4 (`#1517`) — `config.py`, `fetch.py`, `parse.py`, public unit and governing recorded-replay tests, private Step 4 retrieval boundary evidence collection `it_sir-retrieval-2026-12-22-v1`, private replay tests, and Section 9 of `research/it-sir-source-access.md`.
- **Out of scope (deferred to later Efforts):**
  - Promoting `declaration.py` from `CatalogueOnly()` to `LiveStages(stages_loader=...)`, adding `"observations"` to `it_sir.portal` `service_policies`, syncing generated reference/policy tables, and public `rr.fetch(...)` integration tests (`#1518` Step 5).
  - Step 6 verification (`#1519`), Step 7 full user documentation & coverage map (`#1520`), and Step 8 manual final review (`#1521`).
  - Excluded products/endpoints (`idro_l_15` CAPTCHA/email form `archivio/actions.php`, partner stations, `hysto=0`, non-river gauges).

---

## 5. Externally observable evidence of success

1. `RivRetrieve/verification-evidence` PR merged to `main` registering `it_sir-retrieval-2026-12-22-v1` (with 100% independent fetch byte parity), `maintenance/observations/it_sir/retrieval` test bindings, `tests/source/test_it_sir_retrieval.py`, and Section 9 of `research/it-sir-source-access.md`; `archive validate`, `pytest -q`, and `ruff` pass.
2. Controlled `verify.py` passes (`status: "passed"`) on the final public Step 4 commit SHA + merged `verification-evidence` `main` SHA across `tests/test_it_sir_retrieval_recorded.py` and private `tests/source/test_it_sir_retrieval.py` (plus existing `it_sir` catalogue checks).
3. Public checks (`pytest tests/test_it_sir_retrieval.py tests/test_it_sir_series.py tests/test_it_sir_catalogue.py`, `ruff check`, `ruff format --check`, `ty check` on `src/rivretrieve/_internal/providers/it_sir/`) and independent adversarial review pass with zero blocking findings.
4. `declaration.py` remains `CatalogueOnly()`, public PR is merged into **`port/it-sir`** (never `main`), Effort `#1517` is commented with a safe public handoff and closed (`COMPLETED`), `#870` remains `- [ ] 🚧`, and disposable worktrees are cleaned up.

---

## 6. Material risks and genuine uncertainty carried forward

- **Pre-validated (`P`) revisions:** SIR explicitly states `P` (*dato prevalidato soggetto ad eventuali modifiche*) may change upon validation to `V`. Keeping `ProviderConfig.cache = None` prevents hidden stale retention; Step 7 docs should surface this revision caveat to users.
- **Undocumented legacy flags or large multi-decade CSVs:** Step 3's verbatim `tipo_dato` policy guarantees unexpected legacy codes do not fail parsing, while columnar Polars parsing keeps ~30,000-row century-long CSVs (e.g., `TOS01004411_idro_p` 1930–2026, `578 KB`) fast well within `tests/benchmarks/live_parsing.py` expectations (to be checked in Step 5).
- **Live network rate-limiting or transient `HTTP 500`:** SIR publishes no numeric rate limit and uses `HTTP 500` for invalid station IDs; Step 4 keeps `HTTP 500` as `FAILED` and preserves the conservative `1.25 s` / `max_in_flight=1` recommendation for Step 5 live runs.
