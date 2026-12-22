# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — provider integration

Establish Step 5 of the `es_aca` provider port on **`port/es-aca`**: wire the
packaged Format v4 catalogue, declared `es_aca.quality` annotations, series
contract, configuration, request planner, and single-pass parser into
RivRetrieve's public discovery and retrieval APIs via a lazy
`LiveStages(stages_loader=...)` declaration in
`src/rivretrieve/_internal/providers/es_aca/declaration.py`, activate
`"observations"` on `_ACA_SOCRATA_POLICY`, verify full public-API and shared
contract compliance offline (`tests/test_es_aca_integration.py`), and confirm
real upstream behavior through a polite ad-hoc live `rr.fetch()` smoke check
across all three admitted Generalitat de Catalunya Socrata views.

Verified completion of the Step 5 work below completes
[#1555](https://github.com/RivRetrieve/RivRetrieve/issues/1555), Step 5 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
[Step 1 vision](2026-12-22-es-aca-source-scope-and-access.md)
([#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551)),
[Step 2 vision](2026-12-22-es-aca-station-catalogue-and-metadata.md)
([#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552)),
[Step 3 vision](2026-12-22-es-aca-series-identity-and-physical-meaning.md)
([#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553)), and
[Step 4 vision](2026-12-22-es-aca-retrieval-behavior.md)
([#1554](https://github.com/RivRetrieve/RivRetrieve/issues/1554)).

In `RivRetrieve/RivRetrieve`, target **`port/es-aca`** as the base branch for
all PRs in Steps 1–7 (**never `main`**).

## Repository state inherited from Steps 1–4 (`port/es-aca`)

All foundational `es_aca` artifacts and runtime retrieval modules are already
merged on `port/es-aca`:

- **Manifest & catalogue gates (already enrolled):** `"es_aca"` is already
  registered in `src/rivretrieve/_internal/provider_manifest.py`
  (`BUILTIN_PROVIDER_IDS`), `tests/conftest.py` (`selected_supporting_inputs`),
  `tests/test_catalogue_source_series.py`, and `tests/test_package.py` (`310`
  station-product pairs across `91` `EA*` river gauging stations + verbatim
  Catalan citation clause).
- **Transport boundary (already compliant):** `generate_catalogue.py` is purely
  offline (reading verified local archive inputs via `catalogues/inputs.py`; no
  live HTTP capture CLI exists in `providers/es_aca/`), satisfying `TID251` with
  zero direct HTTP client imports.
- **Runtime modules (already implemented and `driver.drive()`-tested):**
  - `annotations.py`: `ES_ACA_QUALITY_SCHEMA` (`es_aca.quality`, column
    `nivell_qualitat`).
  - `series.py`: `PRODUCT_SPECS`, `physical_facts`,
    `catalogue_source_descriptions` (pinned in
    `origins.CATALOGUE_BUILD_DECLARATIONS`), `response_series`, and
    `parse_socrata_rows` (preserving 1:N `codi_variable` separation, verbatim
    row order including co-published duplicates and finite outliers, `00:00..23:59`
    `HH:MM` timestamps for `EA101` clock jitter, and fail-closed
    `descripcio_variable` backfill/conflict enforcement).
  - `config.py`: `config()` (`ZoneValue("unknown")`, `Daily(DayDefinition("unknown"),
    DailyLabelTime("00:00"))` daily, `UnknownTemporalSupport()` 5-minute) and
    `window_declarations()` (inclusive `capped-span` `DATE` with
    `fetch_padding=timedelta(0)`, `3650d` daily / `60d` 5-minute).
  - `fetch.py`: `EsAcaRequestPlanner` (`service_id="es_aca.socrata"`,
    `ReplaySafety.SAFE`) with non-Cartesian 10-station daily `hprm-xuw7`
    batching, single-station joint Q+H 5-minute routing across exact disjoint
    `mmzz-keb8` (`<= 2009-12-31`) and `9evs-b5nk` (`2010–2019`) sub-`FetchWindow`s
    with single-probe collapsed `< 1996-01-01` and `> 2019-12-31` tails, and
    stateless module-level `BatchPaginationSpec` (`:id` keyset pagination with
    per-page `OutcomeStatus.SUCCESS`, empty-page `page_interpreted=True`,
    `SANITIZE_AND_UNRESOLVED` early-stop handling, and post-chain dynamic 1:N
    settlement).
  - `parse.py`: Single-pass `parse` and `parse_group` (`PlannedAcquisitionProvider`
    / `SharedParseProvider`) with unrestricted `(es_aca, station, product)`
    `InventorySnapshot.scope` and dynamic 1:N `SUCCESS` / known-series `EMPTY` /
    `NO_MATCH` settlement.

## Settled Step 5 design

### 1. Lazy `LiveStages` provider declaration (`declaration.py`)

Update `src/rivretrieve/_internal/providers/es_aca/declaration.py` to replace
`CatalogueOnly()` with lazy `LiveStages(stages_loader=_load_stages)`:

- Keep `declaration.py` strictly free of top-level imports of `config`, `fetch`,
  `parse`, `series`, or `annotations` so `import rivretrieve`,
  `test_offline_import.py`, and discovery calls (`rr.providers()`,
  `rr.products()`, `rr.find()`, `rr.metadata()`) load only the packaged
  catalogue and declaration headers.
- Inside `_load_stages()`, lazily import `config`, `window_declarations`,
  `EsAcaRequestPlanner`, `parse`, and `parse_group`, and return a `_Stages`
  class exposing:
  - `observation_source = "live"`
  - `config = _config()`
  - `window_declarations = _window_declarations()`
  - `request_planner = EsAcaRequestPlanner()`
  - `parse = staticmethod(_parse)`
  - `parse_group = staticmethod(_parse_group)`
- Omit retired legacy module-level `fetch(...)` wrappers and per-provider
  `issue_codes.py` modules.

### 2. Service policies and open access (`declaration.py`)

- Update `_ACA_SOCRATA_POLICY.operations` from `("catalogue_capture",)` to
  `("observations", "catalogue_capture")`.
- Preserve `_ACA_SOCRATA_POLICY`'s publisher-grounded pacing and concurrency:
  `min_interval_restriction=(1.0, ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, ...)`
  and `OperatingRecommendation(minimum_interval_seconds=1.15, max_in_flight=1, ...)`
  honoring `analisi.transparenciacatalunya.cat/robots.txt` `Crawl-delay: 1`.
- Keep `_ACA_SIG_WFS_POLICY.operations = ("catalogue_capture",)` (SIG WFS is
  used only for catalogue building, never runtime observations).
- Keep `required_credentials = ()` (anonymous open access; no optional Socrata
  `X-App-Token` credential tier in v1).

### 3. `descripcio_variable` conflict watchpoint (`series.py`)

- Retain the Step 4 fail-closed `descripcio_variable` conflict enforcement in
  `series.py` (`0` conflicts confirmed across all `182` `hprm-xuw7`
  `codi_variable` codes, and byte-identical `_BDX` descriptions verified across
  `2009-12-31 | 2010-01-01` for `EA089`, `EA004`, and `EA052`).
- Verify cross-view stability during the Step 5 live smoke check; revisit only
  if real ACA upstream data actually renames `descripcio_variable` across
  `mmzz-keb8` and `9evs-b5nk` for a shared `codi_variable`.

### 4. Shared contract synchronization required by `LiveStages`

Promoting `es_aca` from `CatalogueOnly()` to `LiveStages(stages_loader=_load_stages)`
and adding `"observations"` to `_ACA_SOCRATA_POLICY.operations` requires
updating the shared `--logic-only` repository contract files so the full
offline suite stays green on `port/es-aca`:

- `docs/scripts/coverage_map.py`: add `"es_aca": "ESP"` to `PROVIDER_COUNTRY`
  and remove `"ESP": "Spain"` from `PLANNED_COUNTRY` (enforced by
  `tests/test_coverage_map.py`).
- `README.md`: update provider/country totals (`32` providers across `29`
  countries), add the `es_aca` table row (`91` stations, `Open`), and remove
  `Spain` from `"Countries coming soon"` (enforced by
  `tests/test_coverage_map.py`).
- Generated reference docs: run `scripts/generate_reference.py` to regenerate
  `docs/_generated/reference-tables.md` (`es_aca`: `catalogue-only` → `live`)
  and `docs/request-policies.md` (`es_aca.socrata`: `observations`,
  `catalogue_capture`) (enforced by `tests/test_documentation.py` and
  `tests/test_reference_contracts.py`).
- `tests/test_boundary_probe_harness.py`: enroll the four `es_aca` observation
  products (`5min_discharge`, `5min_stage`, `daily_discharge`, `daily_stage`).
- `tests/test_provider_service_policies.py`: enroll `es_aca.socrata`'s
  `1.0 s` publisher `min_interval_restriction` in weakening-override
  enforcement checks (`PolicyViolationError`).

### 5. Public-API offline integration tests (`tests/test_es_aca_integration.py`)

Add focused source-independent integration tests exercising `es_aca` end-to-end
through RivRetrieve's **public APIs** using an offline stub transport wired
through `monkeypatch.setattr(discovery, "HttpClient", ...)` and an isolated
cache directory via `monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", ...)` (100%
offline under `--logic-only`):

- **Public discovery, policy, and lazy imports:**
  - `rr.providers()` includes `es_aca` with open/unauthenticated access;
    `rr.products(provider="es_aca")` exposes all `4` products;
    `rr.find(provider="es_aca")` and `rr.metadata(...)` resolve all `91`
    stations / `310` station-product pairs; `rr.policy("es_aca")` reports
    `"observations"` on `es_aca.socrata` (`minimum_interval_seconds == 1.15`,
    `max_in_flight == 1`) and rejects weakening interval overrides (e.g.
    `minimum_interval_seconds=0.5`) with `PolicyViolationError`.
  - Confirm in a fresh Python subprocess (matching `tests/test_offline_import.py`)
    that `rr.find(provider="es_aca")` does **not** eagerly import
    `rivretrieve._internal.providers.es_aca.{config,fetch,parse,series,annotations}`.
- **Public retrieval (`rr.fetch()`):**
  - All `4` admitted products (`daily_discharge`, `daily_stage`,
    `5min_discharge`, `5min_stage`) return canonical units (`m3/s`, `m`) and
    `time_zone == "unknown"`.
  - Daily multi-station + joint Q+H batching and 5-minute cross-view
    `2009-12-31 | 2010-01-01` (`mmzz-keb8` + `9evs-b5nk`) stitching preserve a
    single continuous `_BDX` `series_id`.
  - `es_aca.quality` (`nivell_qualitat`) observation annotations are exposed
    through `result.to_polars(annotations=...)`, schema metadata through
    `rr.annotations(result)`, and series metadata through `rr.series(result)`.
  - Parallel 1:N `codi_variable` streams (e.g. `EA012` main channel `4140593`
    vs. fish ladder `4140594`) stay distinct without collapsing, and verbatim
    duplicate rows are preserved.
  - Multi-station partial failure isolation: a transport/HTTP failure on one
    request surfaces `OutcomeStatus.FAILED` while independent stations in the
    same `rr.fetch()` succeed and return observations.
  - Cache round-trip (`cache="reuse"` under a temporary `RIVRETRIEVE_CACHE_DIR`)
    reuses stored observations offline with zero additional HTTP calls.

### 6. Polite ad-hoc live smoke check (not committed in tests)

Before merging Step 5, run an ad-hoc live smoke check (outside committed tests)
using `rr.find(provider="es_aca", ...)` and `rr.fetch(..., cache="bypass")`
against live Generalitat de Catalunya Socrata honoring `_ACA_SOCRATA_POLICY`
(`>= 1.15 s` serial):

1. Daily joint Q+H (`EA089`) and parallel 1:N `daily_stage` (`EA012`:
   `4140593` + `4140594`) on `hprm-xuw7`.
2. Cross-boundary 5-minute `2009-12-31..2010-01-01` (`EA089`), confirming live
   `mmzz-keb8` + `9evs-b5nk` stitching, continuous `_BDX` `series_id`, and
   `descripcio_variable` stability.
3. `EA101` `2008-05-15` clock-jittered 5-minute retrieval on `mmzz-keb8`.
4. Post-2019 out-of-range 5-minute probe confirming single-call `NO_MATCH`.
5. `result.to_polars(annotations=...)` exposing live `nivell_qualitat` values.

Record concise live smoke-check findings in the Step 5 PR / `#1555` handoff
summary. All committed tests remain strictly offline (`--logic-only`).

## Scope exclusions (deferred to Steps 6–7)

- **No `tests/benchmarks/live_parsing.py` workload addition** in Step 5.
- **No `RivRetrieve/verification-evidence` changes** in Step 5 unless the live
  smoke check uncovers an unexpected upstream behavior requiring new retained
  witnesses.
- **Step 6 (`#1556` — Verification):** Recorded-response observation
  certification against genuine retained `verification-evidence` captures,
  controlled `verify.py` certification, wheel/sdist checks, and any external
  sanity comparison.
- **Step 7 (`#1557` — User documentation):** Expand the existing catalogue-only
  placeholder `docs/providers/es_aca.md` into full user documentation (usage
  examples, caveats on unvalidated `NQ_REV0` outliers, co-published duplicates,
  unknown time zone/datum, 5-minute `1996–2019` epoch span, and `es_aca.quality`
  annotations) plus any coverage-map SVG/asset regeneration and final narrative
  doc updates (beyond the minimal Step 5 contract sync in `README.md`,
  `docs/scripts/coverage_map.py`, and `scripts/generate_reference.py`).

## Evidence of completion

1. `src/rivretrieve/_internal/providers/es_aca/declaration.py` updated to lazy
   `LiveStages(stages_loader=_load_stages)` with `"observations"` added to
   `_ACA_SOCRATA_POLICY.operations` on `port/es-aca`, plus synced
   `docs/scripts/coverage_map.py`, `README.md`, regenerated
   `docs/_generated/reference-tables.md` and `docs/request-policies.md` (via
   `scripts/generate_reference.py`), `tests/test_boundary_probe_harness.py`,
   and `tests/test_provider_service_policies.py`.
2. `tests/test_es_aca_integration.py` and the shared `--logic-only` test suite
   (including `tests/test_offline_import.py`,
   `tests/test_provider_architecture_contracts.py`,
   `tests/test_public_policy_wiring.py`, `tests/test_request_policy.py`,
   `tests/test_provider_service_policies.py`,
   `tests/test_boundary_probe_harness.py`, `tests/test_coverage_map.py`,
   `tests/test_documentation.py`, `tests/test_reference_contracts.py`,
   `tests/test_package.py`, `tests/test_catalogue_source_series.py`, and all
   `tests/test_es_aca_*.py`) pass with zero errors.
3. `ruff check`, `ruff format --check`, and
   `ty check src/rivretrieve/_internal/providers/es_aca` pass with zero errors.
4. Ad-hoc polite live `rr.find()` + `rr.fetch()` smoke check succeeds across
   `hprm-xuw7`, `mmzz-keb8`, and `9evs-b5nk` and is summarized on `#1555`.
5. PR merged to **`port/es-aca`** (never `main`) after independent review and
   passing checks; `#1555` closed as `COMPLETED` while `#542` remains open and
   `#870` remains `- [ ] 🚧`. Stop at the Step 5 handoff; do not begin Steps 6–7.
