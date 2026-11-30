# United Kingdom `uk_nrfa`: final review alignment and merge into `main`

All seven delivery Efforts for the UK National River Flow Archive (`uk_nrfa`)
provider port are complete on `port/uk-nrfa`, and Step 6 verification evidence
(including the 10-gauge CAMELS-GB comparison) is already merged on
`RivRetrieve/verification-evidence` `main`. However, `port/uk-nrfa` diverged
from `main` on 2026-11-16 and is missing major shared-engine and contract
incorporations that have since landed on `main`.

Before Thiago runs his manual verification notebook (in his private
`rivretrieve-review-notebooks` repository) and approves the final merge, bring
`port/uk-nrfa` up to date with `origin/main`, adopt the new engine contracts,
re-integrate `uk_nrfa`'s 30-day cache retention feature cleanly onto `main`'s
refactored engine, rebuild and re-certify the packaged catalogue, and pass all
checks on the final tip. Merge `port/uk-nrfa` into `main` only after Thiago
explicitly approves in [#597](https://github.com/RivRetrieve/RivRetrieve/issues/597).

Delivering this vision, including the approved merge into `main`, completes
[Effort #597](https://github.com/RivRetrieve/RivRetrieve/issues/597) under
[Program #347](https://github.com/RivRetrieve/RivRetrieve/issues/347) (shared UK
context: [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582)). Steps 1
through 7 (`#587`, `#584`, `#595`, `#594`, `#590`, `#583`, `#593`) are closed.

## Starting state and repository context

At the time of authoring (`2026-11-28`):

- `RivRetrieve` `origin/port/uk-nrfa` is at `f9fbd7f1` (PR `#908`, Step 7 user
  documentation), whose merge base with `main` is `872defc6` (`2026-11-16`,
  right after `dk_vanda` PR `#849`).
- `RivRetrieve` `origin/main` is at `04e5b08d`, adding six providers
  (`co_ideam`, `ar_ina`, `au_bom`, `cl_dga`, `ee_est`, `si_arso`) plus
  calendar-month selection (`#917`), efficient shared retrieval (`#997` /
  `#938`), canonical ISO 8601 series frequencies (`#1032`), multi-timezone /
  regional sampling guidance (`#1085`), shared source request planning
  (`#1094`), numeric overlap guidance for external dataset comparisons
  (`#1097`), station explorer v3 catalogue (`#1110`), the documented Step 8
  review gate (`0626a83d`), shared publisher request policy, quota coordinator,
  and scheduler (`#1128`), and migration of all 22 built-in providers to shared
  policy and request planning (`#1130`, `#1131`). `main` currently has **22
  providers in 21 countries**, so adding `uk_nrfa` brings the package to **23
  providers in 22 countries**.
- `RivRetrieve/verification-evidence` `main` already includes the Step 6
  verification collection and 10-gauge CAMELS-GB comparison (`99992af`, PR
  `#102`).
- A trial merge of `origin/port/uk-nrfa` (`f9fbd7f1`) with `origin/main`
  (`04e5b08d`) conflicts in:
  - shared-engine files touched by `uk_nrfa`'s 30-day cache retention feature:
    `src/rivretrieve/_internal/driver.py`,
    `src/rivretrieve/_internal/providers/registration.py`, and
    `src/rivretrieve/_internal/store/accumulation.py`;
  - routine cross-provider files: `README.md`, `docs/scripts/coverage_map.py`,
    `tests/test_ca_eccc_config.py`,
    `tests/test_catalogue_origin_certification.py`,
    `tests/test_catalogue_source_series.py`, `tests/test_discovery.py`,
    `tests/test_live_numeric_values.py`, `tests/test_package.py`,
    `tests/test_public_representative_source_series.py`, and
    `tests/test_station_metadata_packaging.py`.

Already satisfied on `port/uk-nrfa` (no hydrological scope rework needed):

- **Catalogue and product scope:** 10 flow/stage products (`gdf`, `ndf`, `gmf`,
  `nmf`, `amax-flow`, `amax-stage`, `pot-flow`, `pot-stage`, `gauging-flow`,
  `gauging-stage`), 1,604 stations, 9,052 advertised station-product
  associations, WGS84 coordinates, `gauge_zero` vertical reference on stage
  products, and NRFA API Terms attribution/licence provenance.
- **External benchmark numeric overlap (`#1097`):**
  `research/nrfa-camels-gb-comparison.md` in `verification-evidence` already
  reports exact non-null overlapping day counts across all 10 deterministically
  sampled (`seed=42`) gauges (`671/671` matched in catalogue) and records the
  `1883` historical-depth check at station `39001`.
- **Regional / timezone sampling (`#1085`):** The UK operates under a single
  timezone regime, and both Great Britain and Northern Ireland stations are
  already covered in verification.

## 1. Canonical ISO 8601 frequencies (`#1032`)

`uk_nrfa` currently declares legacy frequency strings (`"daily"` on `gdf`/`ndf`
and `"monthly"` on `gmf`/`nmf`) in
`src/rivretrieve/_internal/providers/uk_nrfa/series.py`.

- Migrate `uk_nrfa/series.py` to canonical ISO 8601 frequency tokens (`"P1D"`
  for `gdf`/`ndf`, `"P1M"` for `gmf`/`nmf`; peak and gauging products remain
  `None` / unknown).
- Rebuild `src/rivretrieve/_internal/providers/uk_nrfa/catalogue/` through
  `verify.py --catalogue-inputs` (in the separate
  `RivRetrieve/verification-evidence` repository) so packaged
  `source_series.json`, `series_claims.parquet`, provenance, and
  `croissant.json` match the canonical frequency contract and current origin
  certification checks.
- Update `docs/providers/uk_nrfa.md` (including the opening example's
  `frequency="P1D"` filter) and `uk_nrfa` unit/recorded/documentation tests.

## 2. Calendar-month selection for monthly products (`#917`)

On `port/uk-nrfa`, `gmf` and `nmf` carry `label_kind="year_month"` (`YYYY-MM`)
with `clipping_axis=ClippingAxis.SOURCE_TIMESTAMP`, predating `#917`.

- Switch `gmf` and `nmf` in `uk_nrfa/series.py` to
  `clipping_axis=ClippingAxis.CALENDAR_MONTH`.
- Update `uk_nrfa` retrieval/public/series tests and `docs/providers/uk_nrfa.md`
  to cover calendar-month clipping behavior for `gmf` and `nmf` (including
  partial-month start/end boundaries).

## 3. Shared source request planning (`#1094`)

`uk_nrfa` currently uses the legacy `window_declarations` and
`SHARED_ACQUISITION_PRODUCTS` mechanism (`declaration.py`, `config.py`, and
manual per-station peak-metadata caching in `fetch.py`) to deduplicate the
`/station-info` `peak-flow-metadata` lookup across co-requested peak products
(`amax-flow`, `amax-stage`, `pot-flow`, `pot-stage`).

- Migrate `uk_nrfa` to a `UkNrfaRequestPlanner` implementing
  `SourceRequestPlanner` (following `LtLhmtRequestPlanner`,
  `EeEstRequestPlanner`, and `SiArsoRequestPlanner` on `main`), declare
  `request_planner` on `_Stages`, and remove both `shared_acquisition_products`
  / `SHARED_ACQUISITION_PRODUCTS` and the legacy `fetch` attribute from
  `_Stages` (under `#1130`, `registration.py` and
  `tests/test_provider_architecture_contracts.py` forbid legacy
  `_Stages.fetch`).
- Preserve one `/station-info` `peak-flow-metadata` HTTP request per station
  when multiple peak products are requested together, while keeping each
  `/time-series` product request independent and preserving bounded per-product
  failure isolation.
- Keep module-level `uk_nrfa.fetch.fetch()` routed through
  `execute_planned_acquisition` so direct `fetch()` calls (used in tests) and
  `driver.drive()` share one planning path.
- Add `--logic-only` end-to-end planner tests exercising `driver.drive()` /
  `rr.fetch()` for co-requested peak products (confirming single `/station-info`
  request deduplication), mixed peak + non-peak selections, and isolated
  failure handling.

## 4. Efficient shared retrieval (`#997` / `#938`) and publisher request policy (`#1128`, `#1130`)

- Review `uk_nrfa/parse.py` and `uk_nrfa/series.py` against the `#938` / `#997`
  shared-retrieval conventions (memoized series/fact definitions, clean
  single-pass JSON decoding without retaining mutable state across requests)
  and align any gaps.
- Declare a `PublisherServicePolicy` in `uk_nrfa/declaration.py`
  (`service_policies=(...)` targeting `https://nrfaapps.ceh.ac.uk`, with a
  conservative `OperatingRecommendation` matching the `#1130` pattern used by
  other providers on `main` without inventing an undocumented stricter numeric
  rate cap) and attach its `service_id` on `UkNrfaRequestPlanner`'s planned
  lookup and observation requests. Under `#1130`, `registration.py` and
  `tests/test_provider_architecture_contracts.py` require every `LiveStages`
  provider to declare at least one service policy.

## 5. Re-integrate 30-day cache retention (`CacheConfig.max_retention`)

Clause 3.5 of the NRFA API Terms limits temporary client caching to 30 calendar
days. `port/uk-nrfa` implemented `CacheConfig.max_retention` in `engine.py`,
`driver.py`, `providers/registration.py`, and `store/accumulation.py` with full
coverage in `tests/test_cache_retention.py`.

- Re-integrate `CacheConfig.max_retention` cleanly on top of `origin/main`'s
  post-`#1128` `engine.py`, `driver.py`, `providers/registration.py`, and
  `store/accumulation.py` without regressing `#917`, `#997`, `#1094`, or
  `#1128` behavior.
- Keep `tests/test_cache_retention.py` and `uk_nrfa`'s 30-day eviction /
  `audit_cache` / `cache_status` checks passing.

## 6. Branch integration, verification, manual review, and Step 8 merge gate

### `RivRetrieve` branch and cross-provider updates
- Linearly rebase `port/uk-nrfa` onto current `origin/main` (0 merge commits;
  push with `--force-with-lease`) so all engine contracts (`#917`, `#997`,
  `#1032`, `#1094`, `#1128`) are present on the branch.
- Land the alignment, catalogue rebuild, and doc/test updates on `port/uk-nrfa`
  via PR into `port/uk-nrfa`. If `origin/main` advances before final
  certification, perform a final linear rebase onto `origin/main`
  (`--force-with-lease`) before recording the final acceptance receipt.
- Regenerate and update all cross-provider files that depend on the provider
  set:
  - script-regenerated artifacts: `docs/assets/coverage-map.png` and
    `docs/_generated/reference-tables.md`;
  - hand-updated prose and tests: `README.md` (**23 providers / 22 countries**),
    `docs/catalogue-provenance.md`, and cross-provider test suites (including
    `tests/test_frequency.py`, `tests/test_package.py`,
    `tests/test_discovery.py`, `tests/test_catalogue_origin_certification.py`,
    `tests/test_station_metadata_packaging.py`, etc.);
  - verify `docs/scripts/generate_station_catalogue.py` runs cleanly with the
    station explorer v3 catalogue (`#1110`).

### Verification and `verification-evidence`
On the final aligned `port/uk-nrfa` tip, verify all checks pass:

- `ruff format --check src tests scripts docs/scripts/coverage_map.py` and
  `ruff check src tests scripts docs/scripts/coverage_map.py`;
- `ty check src`;
- `scripts/generate_reference.py --check` and
  `scripts/check_lockfile_sources.py`;
- full `uv run pytest --logic-only`;
- required GitHub Actions CI checks;
- controlled `verify.py --catalogue-inputs` certification (from
  `RivRetrieve/verification-evidence`) against the final rebased tip covering
  the `uk_nrfa` observation/recorded suites and catalogue origin / descriptor /
  station-metadata certification (`-k uk_nrfa`), with the fresh acceptance
  receipt merged into `verification-evidence` `main` via PR.

### Manual review and merge gate (`#597`)
- Post the complete alignment and verification summary (including receipt links)
  in [#597](https://github.com/RivRetrieve/RivRetrieve/issues/597).
- **Stop for Thiago's manual verification notebook** (`uk_nrfa_review.ipynb` in
  his separate private `rivretrieve-review-notebooks` repository, run locally
  against the aligned `port/uk-nrfa` branch).
- **Do not open or merge the final PR from `port/uk-nrfa` into `main` until
  Thiago explicitly approves in `#597`.** Passing checks, closed Efforts
  `#587`–`#593`, or this vision do not authorize merging on their own. If manual
  review surfaces fixes, land them on `port/uk-nrfa`, re-run checks, and record
  a fresh receipt before merging.
- Once Thiago explicitly approves the final tip in `#597`, open and merge the
  PR from `port/uk-nrfa` into `main` with a **merge commit**, verifying that the
  PR text and merge payload contain no unintended closing keywords for issues
  other than `#597`. After merge, update the provider ports tracker (`#870`) to
  mark `uk_nrfa` merged.

## Out of scope

- Changing `uk_nrfa`'s settled hydrological scope (the 10 flow/stage products),
  native unit semantics, `gauge_zero` vertical reference, or NRFA API Terms
  attribution and 30-day retention policy.
- Modifying `docs/maintenance/provider-ports.md` or other providers' guides.
- Committing private review notebooks or private verification evidence into the
  public `RivRetrieve` repository.
- Capturing new live HTTP recordings unless an existing retained capture is
  proven insufficient after aligning with `#917` / `#1032` / `#1094` / `#1128`.
