# Ireland `ie_opw`: final review alignment, manual verification, and merge into `main`

Bring `port/ie-opw` up to date with recent engine and repository changes on
`main`—specifically the `#1128`/`#1130`/`#1133` shared publisher request policy
and scheduler architecture, the `#1146` columnar v3 catalogue / lazy pushdown /
decoupled provenance / lazy `LiveStages` / bundle v6 architecture, and the newly
merged `ee_est` (#1115), `si_arso` (#1127), and `uk_nrfa` (#1139) providers—plus
fold in docs PR #1144 (`Shared gauges with ie_epa`), rebuild the packaged
catalogue to columnar format v3 via controlled `verify.py --catalogue-inputs`,
re-verify the complete provider end to end, and then produce and execute the
manual review notebook (`ie_opw_review.ipynb`) against the updated branch before
any final approval to merge `port/ie-opw` into `main`.

Delivering this vision—including manual verification and Thiago's explicit
approval to merge `port/ie-opw` into `main`—completes
[Effort #987](https://github.com/RivRetrieve/RivRetrieve/issues/987) under
[Program #354](https://github.com/RivRetrieve/RivRetrieve/issues/354). Steps 1
through 7 (#980 to #986) are closed; their evidence lineage and the Step 8
review guide are recorded in
[#987](https://github.com/RivRetrieve/RivRetrieve/issues/987#issuecomment-7119764216).

## Starting state and repository context

At the time of this revision:

- `RivRetrieve` `origin/port/ie-opw` is at `0c623e45` (23 linear `ie_opw` commits
  plus commit `47388f1e` — equivalent to `f341deaf` on `origin/main` — above
  merge-base `41afaff8`, 2026-11-27; `git rebase origin/main` drops the
  duplicate `47388f1e` cleanly).
- `RivRetrieve` `origin/main` is at `9dcf7ccf`, adding:
  - three new providers: `ee_est` (#1115), `si_arso` (#1127), and `uk_nrfa`
    (#1139), bringing `main` to **23 active providers across 22 countries**
    (24 enrolled including deferred `za_dws`);
  - the shared publisher request policy, quota coordinator, and scheduler
    architecture (`#1125` / `#1128` / `#1130` / `#1133`), which requires every
    live provider to declare `service_policies`, forbids legacy `_Stages.fetch`,
    requires `PlannedObservationRequest.service_id`, and enforces the `TID251`
    transport boundary across all provider modules (including
    `generate_catalogue.py`);
  - columnar v3 packaged catalogues, lazy pushdown, lazy `LiveStages`, decoupled
    provenance (`rr.provenance(...)`), and bundle format v6 (`#1146`);
  - source annotation snippets in `README.md` (#1131);
  - the documented Step 8 provider review gate (`0626a83d`).
- Open docs PR [#1144](https://github.com/RivRetrieve/RivRetrieve/pull/1144)
  against `port/ie-opw` adds a `Shared gauges with ie_epa` note for gauges
  `10047`–`10050` in `docs/providers/ie_opw.md`.
- `RivRetrieve/verification-evidence` already has all `ie_opw` collections and
  Step 1–8 acceptance receipts landed on `main` in `8712f946` (VE #179).

Already satisfied on `port/ie-opw` (no rework needed unless manual review
uncovers a defect):

- **Catalogue scope and complete availability census:** 385 inland flowing river
  and stream gauges (`00001..41000`), 12 admitted products (9 daily `year.json`
  + 3 instantaneous `*_complete.zip`), 4,620 station-product pairs with 0
  `"unknown"` entries (`3,788` available, `832` unavailable as of 2026-11-27).
- **Canonical ISO 8601 frequencies (#1032) and `#1094` request planning:**
  Daily series use `"P1D"` (`calendar_day`, UTC `+00:00`), instantaneous series
  leave `frequency` as `not_established`, and `IeOpwRequestPlanner` already
  implements `SourceRequestPlanner` with per-`(station, parameter)` daily
  `year.json` coalescing.
- **Transport boundary (`#1133` `TID251`) and verbatim catalogue terms (`#1146`):**
  `src/rivretrieve/_internal/providers/ie_opw/` contains no direct `httpx`,
  `requests`, `urllib`, or bare `HttpClient` usage, and `generate_catalogue.py`
  already writes verbatim `license` (`CC BY 4.0`) and `citation` into
  `provider.json`.
- **External hydrological benchmarks:** EStreams v1.0 and GRDC-Caravan v0.6
  comparisons are complete and archived in `verification-evidence`.

## Required changes

### 1. Adopt `#1128` / `#1130` / `#1133` / `#1146` provider and test contracts

- In `src/rivretrieve/_internal/providers/ie_opw/declaration.py`:
  - Declare a `PublisherServicePolicy` for OPW Hydro-Data:
    - `service_id="ie_opw.hydro_data"`
    - `host_origins=("https://waterlevel.ie",)`
    - `operations=("observations",)`
    - `recommendations=OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, reason=...)`
    - `notes` citing OPW's automated-access courtesy notice (`waterlevel@opw.ie`).
  - Do **not** declare a hard `PublisherRestriction` (`min_interval_restriction`
    or `max_in_flight_restriction`): OPW asks automated systems to notify
    `waterlevel@opw.ie` but does not publish a numeric server-enforced rate
    limit. The `1.0 s` sequential default is a conservative RivRetrieve
    operating recommendation (overridable via `rr.policy()`).
  - Switch to lazy `LiveStages(stages_loader=_load_stages)` (`#1146`), moving
    `config`, `fetch`, and `parse` imports inside `_load_stages()` so cold
    import/discovery imports zero provider fetch/parse modules
    (`tests/test_catalogue_lazy_pushdown.py`).
  - Pass `service_policies=(_HYDRO_DATA_POLICY,)` to `ProviderDeclaration`.
  - Remove `fetch = staticmethod(fetch)` from `_Stages` (forbidden by
    `tests/test_provider_architecture_contracts.py`).
- In `src/rivretrieve/_internal/providers/ie_opw/fetch.py`:
  - Set `service_id="ie_opw.hydro_data"` on every `PlannedObservationRequest`
    constructed by `IeOpwRequestPlanner.plan_observations(...)`.
  - **Keep** the module-level `fetch(...)` helper delegating to
    `execute_planned_acquisition(...)` (matching all other live providers
    migrated in `#1130` and keeping
    `verification-evidence/tests/source/test_ie_opw_retrieval.py` compatible).
- In `docs/providers/ie_opw.md`:
  - Update the rate-limiting note to accurately reflect the `1.0 s` sequential
    default operating recommendation under `rr.policy()`.
  - Fold in PR [#1144](https://github.com/RivRetrieve/RivRetrieve/pull/1144)
    (`Shared gauges with ie_epa` section and cross-link for gauges
    `10047`–`10050`).
- In tests:
  - Enroll `ie_opw` in `tests/test_provider_service_policies.py` and bump its
    provider count assertion (`23` → `24`).
  - Migrate `tests/test_ie_opw_public.py` from removed
    `result.provenance.acquisition_provenance` to `rr.provenance("ie_opw")` plus
    direct `result.provenance.license` / `.citation` assertions (`#1146`), and
    re-verify archival bundle roundtrips under bundle format v6
    (`tests/test_ie_opw_discovery.py`, `tests/test_ie_opw_public.py`).
  - Bump hardcoded provider counts in `tests/test_catalogue_lazy_pushdown.py`
    (`23` → `24` and `24` → `25`) and `tests/test_frequency.py` (`23` → `24`).

### 2. Sync `port/ie-opw` with `origin/main`, rebuild v3 catalogue, and regenerate cross-provider artifacts

- First, linearly rebase `port/ie-opw` onto current `origin/main`
  (`>= 9dcf7ccf`, 0 merge commits; push with `--force-with-lease`), resolving
  the 15 conflicted cross-provider files so `ee_est`, `si_arso`, `uk_nrfa`, and
  `ie_opw` are all present.
- Land the Section 1 changes and cross-provider updates on `port/ie-opw` (or via
  an alignment PR targeting `port/ie-opw`, waiting for explicit approval before
  merging any PR). If `origin/main` advances before final certification, perform
  a final linear rebase onto `origin/main` (`--force-with-lease`) before
  recording the final acceptance receipt.
- Rebuild `src/rivretrieve/_internal/providers/ie_opw/catalogue/` to columnar
  format v3 (`physical_facts.parquet`, `source_series.parquet`, `format.json`
  v3 with `provenance_sha256 == sha256(provenance.json)`, removing legacy
  `source_series.json`) via controlled `verify.py --catalogue-inputs` pinned to
  the post-rebase code commit.
- Update and regenerate all cross-provider files:
  - Script-regenerated artifacts: `docs/assets/coverage-map.png` and
    `docs/_generated/reference-tables.md`;
  - Hand-updated prose and tests: `README.md` (**24 active providers across 23
    countries**, removing Ireland from `Countries coming soon`, preserving
    `#1131` source annotation snippets), `docs/catalogue-provenance.md` (**25
    enrolled providers across 24 countries**, **twenty-one live providers**,
    including deferred `za_dws`), `docs/station-metadata.md`, and the 12
    conflicted shared test files.
  - Confirm `docs/scripts/generate_station_catalogue.py` runs cleanly with
    `ie_opw` included.

### 3. Re-verify the updated `port/ie-opw` tip

Run and confirm passing on the final rebased `port/ie-opw` tip:

- `ruff format --check src tests scripts docs/scripts/coverage_map.py` and
  `ruff check src tests scripts docs/scripts/coverage_map.py`;
- `ty check src tests`;
- `scripts/generate_reference.py --check` and `scripts/check_lockfile_sources.py`;
- full `uv run pytest --logic-only` (including
  `tests/test_catalogue_lazy_pushdown.py`,
  `tests/test_provider_architecture_contracts.py`, and
  `tests/test_provider_service_policies.py`);
- required GitHub Actions CI checks;
- controlled `verify.py --catalogue-inputs` acceptance run covering the
  `ie_opw` test suite and catalogue origin/descriptor/metadata certification,
  with the acceptance receipt opened as a PR to `verification-evidence` `main`.

### 4. Manual verification notebook (`rivretrieve-review-notebooks`)

**After** sections 1–3 are in place on `port/ie-opw`, create and execute the
manual verification notebook against the updated branch:

- Create `ie_opw_review.ipynb` in the local review checkout
  (`RivRetrieve-review/notebooks/ie_opw_review.ipynb`) following the 20-section
  structure of recent review notebooks (e.g., `nl_rws_review.ipynb`).
- Cover `ie_opw`-specific behavior thoroughly:
  - Offline catalogue (`describe`, `products`, `find`, `pick`, `rr.metadata`,
    `rr.provenance("ie_opw")`, 385 gauges, 0 `"unknown"` pairs);
  - Live `fetch` across all 12 admitted products (9 daily `year.json` + 3
    instantaneous `*_complete.zip`);
  - Coalesced daily `year.json` request planning (`IeOpwRequestPlanner`:
    requesting daily mean/min/max for one parameter in a single HTTP GET);
  - Missing `-1`/`255` sentinel omission from `result.data` and preservation
    with `measured=False` in `ie_opw.series` and `ie_opw.daily_stage` (e.g.,
    closed gauge `06025` Burley);
  - Negative below-OD stage readings (`30061`) and
    `vertical_reference="above_sea_level"` / `vertical_datum=not_established`;
  - Uncalibrated water temperature (`quality_code=254`);
  - Deep-history streaming ZIP retrieval (`07012` Boyne at Slane Castle back to
    1940);
  - `rr.policy()` inspection and sequential `1.0 s` pacing behavior;
  - Hydrograph plots, coverage map, manual spot-checks against
    `https://waterlevel.ie/hydro-data/`, documentation check, and Section 20
    review notes.
- Sync the executed notebook from `RivRetrieve-review/notebooks/` into
  `thiagovmdon/rivretrieve-review-notebooks` (`notebooks/ie_opw_review.ipynb`)
  using `rivretrieve-review-notebooks/sync.sh` (which copies `*review*.ipynb`
  and pushes to `main`), and add `ie_opw` to `rivretrieve-review-notebooks/README.md`.

## Approval and merge gates

- Post the updated verification summary and receipt links in
  [#987](https://github.com/RivRetrieve/RivRetrieve/issues/987).
- **Never merge any PR**—vision PR, `port/ie-opw` alignment PR,
  `verification-evidence` PR, or final `port/ie-opw` → `main` PR—without
  Thiago's explicit per-PR approval.
- **Never close, reopen, or label GitHub issues**, and never add `Closes`,
  `Fixes`, or `Resolves` keywords without explicit per-issue approval.
- **Never add `Claude-Session` trailers** to commits or PRs.
- If the manual review notebook surfaces any defect on `port/ie-opw`, fix it on
  `port/ie-opw`, re-run verification, and record a fresh acceptance receipt
  before requesting final merge approval.

## Out of scope

- Changing `ie_opw` hydrological data behavior, unit conversions, timezone
  semantics, `annotations.py`, or station/series catalogue scope (unless the
  manual review uncovers a defect).
- Modifying other providers' implementations or guides.
- Capturing new live HTTP recordings unless an existing retained capture is
  proven insufficient.
