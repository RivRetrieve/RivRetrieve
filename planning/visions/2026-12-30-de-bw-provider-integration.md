# Germany (Baden-Württemberg): LUBW UDO 4.0 (`de_bw`) — provider integration

Establish and verify Step 5 of the `de_bw` provider port: promote `de_bw` on
`port/de-bw` (never `main`, **zero shared-engine edits**) from `CatalogueOnly()`
to a live public provider via lazy `LiveStages(stages_loader=...)` and
`PublisherServicePolicy` (`de_bw.udo`) in `plugin.py`, update `README.md` and
generated reference/request-policies tables, add offline public API and
service-policy tests (`tests/test_de_bw_public.py` and
`tests/test_provider_service_policies.py`), and run a bounded read-only live
`rr.fetch(...)` smoke check against LUBW UDO 4.0.

Verified completion of the Step 5 work below completes
[#1689](https://github.com/RivRetrieve/RivRetrieve/issues/1689), Step 5 of
[Program #884](https://github.com/RivRetrieve/RivRetrieve/issues/884) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/maintenance/testing.md](../../docs/maintenance/testing.md), and the
completed Steps 1–4 visions on `port/de-bw`:

- [Step 1: source, scope and access](2026-12-30-de-bw-source-scope-and-access.md)
  ([#1685](https://github.com/RivRetrieve/RivRetrieve/issues/1685), PR `#1701`)
- [Step 2: station catalogue and metadata](2026-12-30-de-bw-station-catalogue-and-metadata.md)
  ([#1686](https://github.com/RivRetrieve/RivRetrieve/issues/1686), PR `#1704`,
  code PR `#1707`, evidence PR `RivRetrieve/verification-evidence#317`)
- [Step 3: series identity and physical meaning](2026-12-30-de-bw-series-identity-and-physical-meaning.md)
  ([#1687](https://github.com/RivRetrieve/RivRetrieve/issues/1687), PR `#1726`,
  code PR `#1729` `f2bb4811`, evidence PR
  `RivRetrieve/verification-evidence#321` `6766924f`)
- [Step 4: retrieval behavior](2026-12-30-de-bw-retrieval-behavior.md)
  ([#1688](https://github.com/RivRetrieve/RivRetrieve/issues/1688), PR `#1742`,
  code PR `#1745` `5b29bd2e`, evidence PR
  `RivRetrieve/verification-evidence#327` `d7a5c77f`)

In `RivRetrieve/RivRetrieve`, target `port/de-bw` as the base branch for all
PRs in Steps 1–7 (**never `main`**), with **zero shared-engine edits** and no
changes to `src/rivretrieve/_internal/providers/de_bw/catalogue/*`. Step 5
requires **no PR in `RivRetrieve/verification-evidence`** unless the bounded
live smoke check reveals an unexpected source discrepancy.

## Established baseline from Steps 1–4

- **Packaged catalogue (`src/rivretrieve/_internal/providers/de_bw/catalogue/`):**
  Format v4 certified catalogue with `255` flowing surface-water *Landespegel*
  (`253` `EPSG:4326`, `2` null-coordinate `unknown` placeholders `1118`/`1462`),
  `4` products (`daily_discharge`, `daily_stage`, `15min_discharge`,
  `15min_stage`), `1,020` `station_products`, `Station` / `Gewässer` metadata
  fields, `license=None`, verbatim `UIS-Nutzungsvereinbarung` `citation`,
  `P1D`/`PT15M`, `statistic="mean"`, `SOURCE_SILENT` temporal & stage-vertical
  facts, and `admission()` supported across all `4` products (`m3/s` `1.0`;
  `cm -> m` `0.01`).
- **Runtime modules (`src/rivretrieve/_internal/providers/de_bw/`):**
  - `series.py`: `SERIES_SPECS`, `product_identity`, `product_facts`,
    `source_series`, `validate_station_id`, `parse_messwert`,
    `ParsedObservationRow`, `parse_payload_rows`.
  - `config.py`: `DeBwSeriesRoute`, `config()` (`ZoneValue("unknown")`,
    `Unit.M3_S`/`Unit.CM`, `UnknownTemporalSupport()`, `cache=None`),
    `window_declarations()` (`WindowGranularity("none")`,
    `WindowRenderingVocabulary.NONE`, `StopConvention.INCLUSIVE`).
  - `fetch.py`: `DeBwRequestPlanner` emitting independent per-station
    clock-free `GET` requests (`ReplaySafety.SAFE`, `Accept: application/json`,
    `service_id=SERVICE_ID`, `interpret_payload=parse`, no `response_meanings`).
  - `parse.py`: columnar `parse()` reusing `parse_payload_rows` and
    `build_rows_frame` (`time_zone="unknown"`, `source_unit=fact.source_unit.value`,
    `AnnotationBundle.empty()`), empty `values: []` → `UNRESOLVED` +
    `INCOMPLETE`, split daily historical `coverage="interval"` vs `<= 2`-day
    mutating tail `coverage="observations"`, rolling 5-day 15-min
    `coverage="observations"`, and bounded `FAILED` (`source.unsupported_structure`).
  - `plugin.py`: exports `PROVIDER_ID = ProviderId("de_bw")`,
    `SERVICE_ID = "de_bw.udo"`, and `PLUGIN` currently set to
    `observations=CatalogueOnly()`, `service_policies=()`.
- **Dynamic registration:** `provider_discovery.py`, `test_boundary_probe_harness.py`,
  and `docs/scripts/coverage_map.py` auto-discover `plugin.py` dynamically; no
  central manifest or `coverage_map.py` edit is needed.

## Settled Step 5 integration design

### 1. Lazy `LiveStages` and `PublisherServicePolicy` (`plugin.py`)

- Update `src/rivretrieve/_internal/providers/de_bw/plugin.py` (following
  `de_rlp/plugin.py`):
  - Keep `plugin.py` strictly free of eager sibling imports (all sibling modules
    except `__init__` and `plugin`, including `config`, `fetch`, `parse`,
    `series`, `catalogue_build`, `generate_catalogue`, and `origins`) so
    `tests/test_catalogue_lazy_pushdown.py`,
    `tests/test_provider_plugin_contract.py`, and
    `tests/test_provider_architecture_contracts.py` remain green.
  - Define lazy `_load_stages() -> type` importing `config`,
    `window_declarations`, `DeBwRequestPlanner`, and `parse` inside the loader
    and returning a stages class exposing:
    - `observation_source = "live"`
    - `config = _config()`
    - `window_declarations = _window_declarations()`
    - `request_planner = DeBwRequestPlanner()`
    - `parse = staticmethod(_parse)`
    *(No `parse_group` is needed because `de_bw` issues strictly per-station,
    single-consumer requests.)*
  - Define `_UDO_POLICY = PublisherServicePolicy(...)`:
    - `service_id=SERVICE_ID` (`"de_bw.udo"`)
    - `host_origins=("https://umweltdaten.lubw.baden-wuerttemberg.de",)`
    - `operations=("observations", "catalogue_capture")`
    - `recommendations=OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, timeout_seconds=60.0, reason="Conservative RivRetrieve operating recommendation for LUBW UDO 4.0 EXPORTVIEWS requests.")`
    - `notes="LUBW publishes no numeric rate limit for umweltdaten.lubw.baden-wuerttemberg.de/w/ (robots.txt returns HTTP 404); UIS-Nutzungsvereinbarung notes interfaces may change without guarantee."`
  - Update `PLUGIN`:
    - `observations=LiveStages(stages_loader=_load_stages)`
    - `service_policies=(_UDO_POLICY,)`
    - Keep `provider_id=str(PROVIDER_ID)`, `countries=("DEU",)`,
      `catalogue=Path(__file__).with_name("catalogue")`,
      `required_credentials=()` unchanged, and update the module docstring to
      reflect live `LiveStages` integration.

### 2. Generated reference tables and `README.md`

- Regenerate `docs/_generated/reference-tables.md` and
  `docs/request-policies.md` via `scripts/generate_reference.py` so `de_bw`
  transitions from `catalogue-only` to `live` and `de_bw.udo` appears in the
  request-policies table. Verify `scripts/generate_reference.py --check`,
  `tests/test_documentation.py::test_generated_reference_is_current`,
  `tests/test_documentation.py::test_generated_service_policies_table_is_current`,
  and `docs/scripts/metadata_fields.py --check` all pass.
- Update `README.md`:
  - Update line 23 provider count from `forty-three different providers in thirty-three countries`
    to `forty-four different providers in thirty-three countries` (Germany is
    already counted, so country count stays `thirty-three`).
  - Add the `de_bw` row alphabetically by provider ID under Germany (between
    `de_bayern` and `de_niwis`) in the `Providers and access` table using
    `Country` = `Germany` (required by `tests/test_coverage_map.py`):
    `| Germany | LUBW Landesanstalt für Umwelt Baden-Württemberg (UDO 4.0) | \`de_bw\` | 255 | Open |`
  - Verify `tests/test_coverage_map.py` passes (including
    `test_catalogue_counts_match_readme_and_observation_capabilities`).

### 3. Public API integration, service-policy, and updated unit tests

- Update existing Step 2/4 assertions in `tests/test_de_bw_catalogue.py` and
  `tests/test_de_bw_retrieval.py` that previously checked
  `isinstance(PLUGIN.observations, CatalogueOnly)` and `PLUGIN.service_policies == ()`
  to assert `isinstance(PLUGIN.observations, LiveStages)` and `de_bw.udo`
  policy registration.
- Add `test_de_bw_service_policy_uses_overridable_recommendation` in
  `tests/test_provider_service_policies.py` (following `de_rlp`), verifying
  `rr.policy("de_bw")` defaults (`de_bw.udo`, `("observations", "catalogue_capture")`,
  `1.0 s`, `max_in_flight=1`, `60.0 s`) and `ServicePolicyOverride` overrides.
- Add `tests/test_de_bw_public.py` exercising the full public RivRetrieve API
  offline with a stubbed `HttpClient` and isolated temporary
  `RIVRETRIEVE_CACHE_DIR`:
  - `rr.providers()` lists `de_bw` (`access == "open"`,
    `required_credentials == []`, `optional_credentials == []`);
    `rr.policy("de_bw")` exposes `de_bw.udo`.
  - `rr.find(provider="de_bw")` / `rr.pick(...)` / `rr.series(...)` /
    `rr.metadata(...)` / `rr.fetch(..., cache="reuse")` across all `4` products
    (`daily_discharge`, `daily_stage`, `15min_discharge`, `15min_stage`):
    - Canonical unit conversion (`m³/s` → `m3/s` factor `1.0`, `cm` → `m` factor
      `0.01`).
    - Published `-999` sentinels preserved as `None` on their timestamps
      distinctly from absent timestamps.
    - Valid negative stage (e.g., `-13,6 cm` → `-0.136 m`) and negative
      discharge preserved verbatim.
    - `time_zone == "unknown"` on returned rows and `rr.to_utc(result)`
      refusal (`FatalContractError`), honoring Step 3 `time_zone = SOURCE_SILENT`.
    - Historical daily `cache="reuse"` returns identical rows with **0**
      additional HTTP requests; mutating intraday today daily mean is returned
      immediately and cleanly replaced on re-fetch.
    - Rolling 5-day 15-min `cache="reuse"` preserves aged-out rows in the
      store while refreshing active queries.
    - Empty `HTTP 200` `values: []` emits `OutcomeStatus.UNRESOLVED` and is
      **not** cached as permanently `EMPTY` (a subsequent `cache="reuse"`
      re-queries the source).
    - HTTP `400`/`500` transport failures isolate to the failing series
      (`OutcomeStatus.FAILED`) while independent sibling series in the same
      `rr.fetch(..., on_issue="ignore")` call succeed normally (note that
      `de_bw` also emits the expected `info` issue
      `provenance.license_not_established` because `license=None`).

### 4. Bounded read-only live smoke check

- After offline tests pass, execute one bounded, polite, read-only live
  `rr.fetch(...)` smoke check against `https://umweltdaten.lubw.baden-wuerttemberg.de`
  (using `de_bw.udo`'s `1.0 s` / `max_in_flight=1` pacing, isolated temporary
  cache directory, not archived) on `2` representative gauges:
  - `105` (*Kirchen-Hausen / Donau*): `daily_discharge` and `15min_discharge`
  - `1137` (*Lontal / Lone*): `daily_stage` and `15min_stage`
- Confirm non-empty canonical rows (`m3/s` and `m` converted from `cm`), valid
  negative stage readings on `1137`, `time_zone == "unknown"`, `rr.to_utc()`
  refusal, and clean `cache="reuse"` hit on a historical daily sub-window;
  record the observed summary in the PR verification notes.

## Step 5 scope boundary (what stays out of Step 5)

- Do **not** modify any shared-engine modules outside
  `src/rivretrieve/_internal/providers/de_bw/` (`git diff --name-only origin/port/de-bw -- src/`
  must be confined strictly to `src/rivretrieve/_internal/providers/de_bw/`).
- Do **not** modify `src/rivretrieve/_internal/providers/de_bw/catalogue/*` or
  open a `RivRetrieve/verification-evidence` PR unless the live smoke check
  uncovers an unexpected source discrepancy.
- Defer to **Step 6 (`#1690`):** private recorded-replay certification
  (`tests/source/test_de_bw_retrieval.py`), multi-station genuine-evidence
  replay across all edge cases, historical depth check (`1922` on `105`), and
  reproducible CAMELS-DE (`DE1*`) hydrograph comparison.
- Defer to **Step 7 (`#1691`):** `docs/providers/de_bw.md`, `docs/README.md`,
  `tests/test_de_bw_documentation.py`, and the Step-7 provider-page /
  service-count / strict-MkDocs doc tests (`test_provider_pages_document_request_policy_consistently`,
  `test_service_policies_generator_surfaces_all_services_bounds_and_drift`,
  `test_documentation_local_links_and_python_syntax`, and
  `tests/test_reference_contracts.py`'s `documentation_site`-backed tests —
  regenerating `docs/request-policies.md` inserts ``[`de_bw`](providers/de_bw.md)``,
  which stays a temporary broken local link until Step 7 creates
  `docs/providers/de_bw.md`; do not weaken those shared tests).

## Step 5 deliverables and evidence of success

1. **Public integration PR (`RivRetrieve/RivRetrieve` targeting `port/de-bw`,
   independently reviewed):**
   - `src/rivretrieve/_internal/providers/de_bw/plugin.py` wired with lazy
     `LiveStages(stages_loader=_load_stages)` and `_UDO_POLICY` (`de_bw.udo`).
   - `docs/_generated/reference-tables.md`, `docs/request-policies.md`, and
     `README.md` updated cleanly.
   - `tests/test_de_bw_public.py`, `tests/test_provider_service_policies.py`,
     `tests/test_de_bw_catalogue.py`, and `tests/test_de_bw_retrieval.py`
     added/updated.
   - Passing checks:
     - `pytest -q --logic-only tests/test_de_bw_public.py tests/test_de_bw_retrieval.py tests/test_de_bw_series.py tests/test_de_bw_catalogue.py tests/test_provider_service_policies.py tests/test_boundary_probe_harness.py tests/test_provider_architecture_contracts.py tests/test_provider_plugin_contract.py tests/test_catalogue_lazy_pushdown.py tests/test_package.py tests/test_coverage_map.py tests/test_documentation.py::test_generated_reference_is_current tests/test_documentation.py::test_generated_service_policies_table_is_current`
     - `python scripts/generate_reference.py --check`
     - `python docs/scripts/metadata_fields.py --check`
     - `ruff check`, `ruff format --check`, and `ty check src`
     - `git diff --name-only origin/port/de-bw -- src/` confined strictly to
       `src/rivretrieve/_internal/providers/de_bw/`
     - Controlled `verify.py --catalogue-inputs` against merged
       `RivRetrieve/verification-evidence` `main` (`d7a5c77f` or newer) covering
       `tests/test_catalogue_origin_certification.py` and
       `tests/test_station_metadata_areas.py` (`-k de_bw`), immediately
       cleaning ephemeral `verify.py` subdirectories afterward.
     - Bounded read-only live `rr.fetch(...)` smoke check on `105` (`Q`) and
       `1137` (`W`) across daily and 15-min products passing cleanly.
2. **Public handoff:** Only after the PR is merged and verified on `port/de-bw`:
   - post a concise, safe public Step 5 handoff summary on
     [#1689](https://github.com/RivRetrieve/RivRetrieve/issues/1689), close
     `#1689`, and confirm `#884` remains open and `#870` stays `- [ ] 🚧`.

Step 5 is complete when the lazy `LiveStages` + `_UDO_POLICY` integration,
generated reference/request-policies tables, `README.md`, public integration
tests, bounded live smoke check, and controlled `verify.py` are merged and
verified on `port/de-bw`, and the safe public handoff summary is posted and
`#1689` is closed. Stop at the Step 5 handoff; do not begin Steps 6–7.
