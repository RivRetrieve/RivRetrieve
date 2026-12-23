# Germany (Bavaria) LfU GKD Bayern (`de_bayern`) — Step 5: Provider integration

**Program:** [RivRetrieve/RivRetrieve#876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
**Effort issue:** [RivRetrieve/RivRetrieve#1223](https://github.com/RivRetrieve/RivRetrieve/issues/1223) — delivering this vision completes `#1223` (leaving `#876` open for Steps 6–7).
**Target branch & merge policy:** All `RivRetrieve/RivRetrieve` PRs target **`port/de-bayern` (never `main`)** and merge via **`--merge` (never `--squash`)**. Evidence updates in `RivRetrieve/verification-evidence` target `main`.

## Outcome

Promote `de_bayern` from Step 2–4 `CatalogueOnly` registration to full lazy `LiveStages` integration so all 12 verified GKD Bayern river products work end to end through RivRetrieve's public API (`rr.find`, `rr.pick`, `rr.series`, `rr.metadata`, `rr.fetch`, `rr.annotations`, persistent store / cache reuse, partial-failure reporting, and request-policy enforcement).

Delivering this step bridges the completed retrieval stages (Step 4, `#1222`, merged on `port/de-bayern` at `39dab4a6`) and the upcoming independent verification and user-documentation steps (`#1224`, `#1225`), while keeping module import lightweight, re-certifying the packaged 17-artifact catalogue with updated capability metadata, closing four small Step 4 review polish items, and proving full catalogue-to-runtime `series_id` and `facts_id` parity across all `4,940` catalogued series.

## Starting State & Key Repository Facts

- **`port/de-bayern` HEAD (`39dab4a6`, Step 4 `#1234`):**
  - `src/rivretrieve/_internal/providers/de_bayern/{config,fetch,parse,series,annotations,origins,station_metadata,generate_catalogue}.py` implement all 12 products, `DeBayernRequestPlanner`, `parse` / `parse_group`, `load_station_codes`, and `de_bayern.series` annotations (`is_virtual_gauge`, `operator`).
  - Shared-engine `WindowDeclaration.start_extension=timedelta(days=1)` is already landed on `port/de-bayern` (`engine.py`, `window_planning.py`) for `de_bayern`'s 31-day sub-daily MESZ summer chunk-seam continuity.
  - `src/rivretrieve/_internal/providers/de_bayern/declaration.py` still declares `observations=CatalogueOnly()` and `_GKD_BAYERN_CATALOGUE_POLICY` (`service_id="de_bayern.gkd_catalogue"`, `operations=("catalogue_capture",)`), while `config.py` / `fetch.py` emit `GKD_SERVICE_ID = "de_bayern.gkd"`.
  - `src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py` (`build_provider_info`, line 563) still writes `"bulk_observations": "false: Step 3 catalogue-only registration; observation retrieval is deferred to Step 5"`, and `origins.py` (line 220) labels the `provider.*` transformation `"RivRetrieve de_bayern identity and catalogue-only capabilities"`.
  - `docs/_generated/reference-tables.md` (line 174) still lists `de_bayern` as `catalogue-only`.
  - `docs/scripts/coverage_map.py` (`PROVIDER_COUNTRY`) and `README.md` (currently `"twenty-nine different providers in twenty-eight countries."` and the provider table) do not yet include `de_bayern`; `tests/test_coverage_map.py` enforces exact parity between non-`CatalogueOnly` providers, `PROVIDER_COUNTRY`, and `README.md` (including `all(len(names) == 1 for names in names_by_code.values())` at line 338, so `de_bayern` must use Country = `Germany` matching `de_pegelonline` for `"DEU"`).
  - `tests/test_boundary_probe_harness.py` (`test_manifest_declarations_define_every_observation_product_obligation`) asserts exact tuple equality against `manifest_boundary_obligations(...)` for all non-`CatalogueOnly` providers.
  - Existing Step 2–4 tests explicitly asserting `CatalogueOnly` / catalogue-only operations: `tests/test_de_bayern_catalogue.py` (lines 151 and 155) and `tests/test_de_bayern_retrieval.py` (line 221).
- **Single-product vs. grouped `station_codes` wiring nuance:** In `de_bayern/fetch.py`, `PlannedObservationRequest.interpret_group` is set only when `len(consumers) > 1` (grouped daily `mean`/`max`/`min` sharing one HTML table). Single-product requests leave `interpret_group=None`, causing the shared engine to call `_Stages.parse(payload, config)` directly. Because `parse()` defaults `station_codes=MappingProxyType({})`, `_load_stages()` must load `station_codes = load_station_codes(Path(__file__).with_name("catalogue"))` once and bind it into **both** `DeBayernRequestPlanner(station_codes=station_codes)` **and** `_Stages.parse` / `_Stages.parse_group` (matching `src/rivretrieve/_internal/providers/it_arpae/declaration.py:112-137` using typed `_bound_parse` / `_bound_parse_group` helpers wrapped in `staticmethod(...)` alongside `observation_source = "live"`); otherwise single-product fetches would silently omit `de_bayern.series` annotations.
- **Verified `series_id` / `facts_id` parity baseline:** Unlike response-discovered providers (`nl_rws` `#1178`, `au_bom`), `de_bayern` has deterministic 1-to-1 station-scoped catalogue `SourceDescriptions` (`origin="catalogue"`, `4,940` `available` pairs, `2,176` `unknown` pairs emitting no `SourceSeries`). Direct inspection confirmed `0 / 4,940` mismatches on `series_id` and `published_id` between `catalogue_series()` and `de_bayern.series.source_series()`, and `0 / 4,940` mismatches on `facts_id` (including all `549 × 4 = 2,196` stage series with per-station `vertical_datum`) when `known_series` is supplied as `driver.py` does during `rr.fetch`.
- **Evidence repo baseline (`RivRetrieve/verification-evidence` `main` at `e4f460929057e3885af2d9c42f65685114b3ff31`):** Holds 6 `de_bayern` collections (`77` retained retrieval HTML captures plus full catalogue/access corpus), Sections 1–8 of `research/de-bayern-source-access.md`, and `tests/source/test_de_bayern_retrieval.py`. Section 8 documents that live probes to `www.gkd.bayern.de` hit an upstream F5 BIG-IP WAF `HTTP 200` `Request Rejected` (`245 B`) page on `2026-12-07T23:46Z`; no live network probes are needed or permitted to be bypassed in Step 5.

## Settled Decisions & Scope

### 1. Lazy `LiveStages` registration & unified service policy (`declaration.py`)

- Switch `declaration.observations` in `src/rivretrieve/_internal/providers/de_bayern/declaration.py` from `CatalogueOnly()` to `LiveStages(stages_loader=_load_stages)`, following the lazy-import pattern in `it_arpae/declaration.py:112-137`, `lt_lhmt/declaration.py`, and `at_ehyd/declaration.py` so importing `rivretrieve` or `de_bayern.declaration` does not eagerly import retrieval modules or read `station_codes.json`.
- Inside `_load_stages()`, set `observation_source = "live"` and load `config()`, `window_declarations()`, `station_codes = load_station_codes(Path(__file__).with_name("catalogue"))`, `DeBayernRequestPlanner(station_codes=station_codes)`, and `station_codes`-bound `parse` / `parse_group` callables (e.g., typed wrapper functions wrapped in `staticmethod(...)` as in `it_arpae/declaration.py`) so both single-product and co-fetched daily requests emit `de_bayern.series` annotations.
- Replace `_GKD_BAYERN_CATALOGUE_POLICY` (`de_bayern.gkd_catalogue`) with a single unified `PublisherServicePolicy` matching `GKD_SERVICE_ID`:
  - `service_id="de_bayern.gkd"`
  - `host_origins=("https://www.gkd.bayern.de",)`
  - `operations=("observations", "catalogue_capture")`
  - `recommendations=OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, timeout_seconds=120.0, reason=...)`
  - No fabricated numeric `QuotaRule` (GKD Bayern publishes no numeric rate limit); record WAF/politeness context concisely in `notes` referencing the published terms and conservative pacing.

### 2. Catalogue capability update, re-certification, and generated docs

- Update `src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py` (`build_provider_info`) to set `"bulk_observations": "none"` (matching `at_ehyd` and `de_pegelonline`).
- Update `src/rivretrieve/_internal/providers/de_bayern/origins.py` (`build_acquisition_provenance`) to replace the `"catalogue-only capabilities"` transformation label with live capability wording (e.g., `"RivRetrieve de_bayern identity and capabilities"`).
- Rebuild and re-certify the packaged 17-artifact catalogue under `src/rivretrieve/_internal/providers/de_bayern/catalogue/` against the merged Step 5 `RivRetrieve/verification-evidence` `main` commit using the retained Step 2–4 inputs (no new live GKD capture).
- Run `scripts/generate_reference.py` so `docs/_generated/reference-tables.md` reflects `de_bayern` as `live`, and verify `scripts/generate_reference.py --check` passes cleanly.
- Update `docs/scripts/coverage_map.py` (`PROVIDER_COUNTRY["de_bayern"] = "DEU"`; Germany is already shaded via `de_pegelonline`, so `docs/assets/coverage-map.png` does not need redrawing) and `README.md` (update `"twenty-nine different providers in twenty-eight countries."` to `"thirty different providers in twenty-eight countries."` and add the `de_bayern` row with `593` stations, `Open`, and Country = `Germany` to satisfy `tests/test_coverage_map.py:338`).
- Update only the top summary table (`Access` row) and opening status paragraph of `docs/providers/de_bayern.md` to state that live observation retrieval is now wired (leaving full user documentation and worked examples to Step 7 `#1225`).

### 3. Step 4 non-blocking review polish items

Fold all four non-blocking review findings from Step 4 (`#1234`) into Step 5:

1. **`fetch.py` (~line 180):** Change the unresolved-station warning `Issue.code` from `"source.unresolved"` to `"source.inventory_unresolved"` so it matches the code inspected by `driver.py` (`3155`).
2. **`parse.py` (~line 195):** Validate non-`"--"` numeric cells in `_parse_german_cell()` against a strict ASCII German decimal regex (`re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})*|\d+)(?:,\d+)?$", re.ASCII)`) before stripping `.` and replacing `,` with `.`, so malformed separators (e.g., `"1.2"`, `"12,3,4"`) or non-ASCII digits raise `UnsupportedSourceStructureError`.
3. **`config.py` (~line 43):** Tighten `_STATION_ID_RE` to ASCII-only `re.compile(r"^[0-9]{8}$")` matching `validate_station_id`'s docstring.
4. **`tests/test_de_bayern_retrieval.py` & existing contract test updates:** Add unit tests covering (a) per-column `parse_group` failure isolation (a corrupted cell in one daily column fails only that product while sibling columns from the same HTML table succeed), (b) table header mismatch producing `OutcomeStatus.FAILED` + `source.unsupported_structure`, and (c) `len(acq.interpretations) == 3` when daily `mean`/`max`/`min` are co-fetched. Update the Step 2–4 assertions in `tests/test_de_bayern_catalogue.py` (lines 151 and 155: `LiveStages`, `de_bayern.gkd`, `operations == ("observations", "catalogue_capture")`) and `tests/test_de_bayern_retrieval.py` (line 221: `LiveStages`), and add `de_bayern`'s 12 `(ProviderId("de_bayern"), ProductId(...))` product obligations to `tests/test_boundary_probe_harness.py`.

### 4. Public integration & `series_id` parity test suite (`tests/test_de_bayern_public.py`)

Add focused public-API tests using mocked HTTP transports (no live network) covering:

- **Exhaustive catalogue-vs-runtime `series_id` / `facts_id` parity:** Iterate all `4,940` series from `rr.series(rr.find(provider="de_bayern"))`, asserting exact equality of `series_id` and `published_id` against `source_series(..., origin="response")` and exact equality of `series_id` and `facts_id` via `_resolve_series()` with `known_series` (guarding against `fi_syke` `#933`, `it_arpae` `d81abf85`, and `nl_rws` `#1178` regressions).
- **End-to-end `rr.pick(selection, series_id=[cat_series_id])` → `rr.fetch(...)` round-trip:** Under both `cache="bypass"` and `cache="reuse"` (asserting zero extra transport calls on reuse) across discharge, stage (confirming `cm → m` conversion and per-station `vertical_datum` / `facts_id` preservation across `m NHN (DHHN2016)`, `m NN (DHHN12)`, `m NN (Alt_System)`, and `24118355` `source_silent`), temperature, and co-fetched daily `mean`/`max`/`min` (one HTTP request serving all three products). Assert zero issues and exact `series_id` / `facts_id` parity across `rr.series(selection)`, `result.data`, and `rr.series(result)`.
- **Annotations on both single-product and grouped fetches:** `rr.annotations(result)` returns `de_bayern.series` (`is_virtual_gauge` `True` on `(virtuell)` composite gauges and `False` on physical gauges; verbatim `operator`) for both single-product and grouped multi-product `rr.fetch` calls.
- **Sub-daily summer chunk-seam continuity:** End-to-end `rr.fetch` spanning >31 summer days confirms `WindowDeclaration.start_extension=timedelta(days=1)` retains `00:00..00:45` MESZ observations at internal chunk seams and clips accurately to the requested window.
- **Persistent store / cache reuse:** Verify cache hit reuse and incremental window extension without duplicate HTTP requests or corrupted metadata.
- **Recoverable partial failures & data fidelity:** Multi-station / multi-product fetches mixing healthy responses with HTTP 404/406/5xx, WAF `HTTP 200` `Request Rejected` (`source.unsupported_structure` → `FAILED`), empty `<table class="tblsort">` (`EMPTY`), `"--"` published nulls (`value=None` retained), and unresolved station/theme (`source.inventory_unresolved` → `UNRESOLVED`) isolate failures cleanly without aborting healthy stations.
- **Policy resolution & lazy import:** Verify `de_bayern.gkd` policy is registered and resolved for `observations` and `catalogue_capture`, and provider architecture/registration contract suites pass.

### 5. Private verification-evidence updates (`RivRetrieve/verification-evidence`)

- Append **Section 9** to `research/de-bayern-source-access.md` documenting Step 5 public-API integration verification (retained-HTML replay through `rr.find`/`rr.pick`/`rr.fetch`/`rr.annotations`, exhaustive `4,940`-series parity check, and unified `de_bayern.gkd` policy). Keep the document free of em-dashes (`\u2014`) and spaced double-hyphens (` -- `).
- Update `tests/source/test_de_bayern_retrieval.py` in `RivRetrieve/verification-evidence` to validate `de_bayern` end to end through the public `rr.find` / `rr.pick` / `rr.fetch` / `rr.annotations` APIs against the genuine retained HTML captures (replacing the Step 4 `CatalogueOnly` check while keeping coverage of all 77 retained retrieval captures).
- Merge the `verification-evidence` PR to `main` **before** final catalogue re-certification in `RivRetrieve` so `croissant.json` / `provenance.json` pin to the finalized `verification-evidence` `main` SHA.

## Explicit Exclusions (Deferred to Steps 6–7)

- **No live GKD Bayern probes in Step 5:** Live probes (including the two Step 4 deferred checks — 32-calendar-day sub-daily wire span and raw malformed-date HTML), `CAMELS-DE` independent verification, historical-reach checks, and discovery/fetch benchmarks belong to **Step 6 (`#1224`)** once the upstream F5 BIG-IP WAF clears. Never attempt to bypass WAF or `robots.txt`.
- **No full user guide in Step 5:** Complete end-user documentation, worked recipes, and caveats in `docs/providers/de_bayern.md` belong to **Step 7 (`#1225`)**.
- **No shared-engine edits expected:** Step 4 already landed `WindowDeclaration.start_extension`. If an unexpected shared-engine bug surfaces during integration, stop and report it rather than silently expanding scope.

## Externally Observable Evidence of Success

1. `RivRetrieve/verification-evidence` PR merged to `main` with Section 9 and updated public-API replay tests (`tests/source/test_de_bayern_retrieval.py`), independently reviewed and passing validation across all collections.
2. `verify.py --catalogue-inputs` passes cleanly across all 6 `de_bayern` collections (`private-source-tests` and `selected-tests` green, 17 packaged catalogue artifacts re-certified against the merged `verification-evidence` `main` SHA). Clean up temporary `verify.py` scratch outputs after inspecting results.
3. Full local checks on the Step 5 branch pass: `uv run pytest --logic-only`, `uv run python scripts/generate_reference.py --check`, `uv run ruff check src tests`, and `uv run ty check src`, including `tests/test_de_bayern_public.py`, `tests/test_de_bayern_retrieval.py`, `tests/test_de_bayern_catalogue.py`, and provider architecture/registration contract suites.
4. Independent code review approves the `RivRetrieve/RivRetrieve` PR targeting `port/de-bayern`, merged via `--merge` with neutral issue references (`#1223` closed only upon verified delivery completion; `#876` remains open; tracker `#870` updated).

## Material Risks & Guardrails

- **WAF still active on `www.gkd.bayern.de`:** All Step 5 verification uses retained HTML captures and mocked transports; do not hit `gkd.bayern.de` live during Step 5.
- **Clean-checkout requirement for `verify.py`:** Neither `RivRetrieve` nor `verification-evidence` checkouts passed to `verify.py` may contain `.venv`, `__pycache__`, or untracked artifacts. Run `verify.py` against clean worktrees and remove multi-GB scratch output directories afterwards.
- **Stage `facts_id` without `known_series`:** Direct low-level unit calls to `parse()` with `known_series=()` intentionally fall back to `vertical_datum = SOURCE_SILENT` for stage; public `rr.fetch(...)` always supplies `known_series` from the catalogue plan. Public round-trip tests must explicitly verify `facts_id` preservation on stage gauges so this wiring cannot regress silently.
