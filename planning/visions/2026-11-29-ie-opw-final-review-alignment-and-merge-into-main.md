# Ireland `ie_opw`: final review alignment, manual verification, and merge into `main`

Bring `port/ie-opw` up to date with recent engine and repository changes on
`main`—specifically the `#1128`/`#1130`/`#1133` shared publisher request policy
and scheduler architecture and the newly merged `ee_est` (#1115) and `si_arso`
(#1127) providers—re-verify the complete provider end to end, and then produce
and execute the manual review notebook (`ie_opw_review.ipynb`) against the
updated branch before any final approval to merge `port/ie-opw` into `main`.

Delivering this vision—including manual verification and Thiago's explicit
approval to merge `port/ie-opw` into `main`—completes
[Effort #987](https://github.com/RivRetrieve/RivRetrieve/issues/987) under
[Program #354](https://github.com/RivRetrieve/RivRetrieve/issues/354). Steps 1
through 7 (#980 to #986) are closed; their evidence lineage and the Step 8
review guide are recorded in
[#987](https://github.com/RivRetrieve/RivRetrieve/issues/987#issuecomment-7119764216).

## Starting state and repository context

At the time of authoring:

- `RivRetrieve` `origin/port/ie-opw` is at `0c623e45` (23 linear `ie_opw` commits
  plus commit `47388f1e` — equivalent to `f341deaf` on `origin/main` — above
  merge-base `41afaff8`, 2026-11-27; `git rebase origin/main` drops the
  duplicate `47388f1e` cleanly).
- `RivRetrieve` `origin/main` is at `ebe8bddd`, adding:
  - two new providers: `ee_est` (#1115) and `si_arso` (#1127), bringing `main`
    to **22 active providers across 21 countries** (23 enrolled including
    deferred `za_dws`);
  - the shared publisher request policy, quota coordinator, and scheduler
    architecture (`#1125` / `#1128` / `#1130` / `#1133`), which requires every
    live provider to declare `service_policies`, forbids legacy `_Stages.fetch`,
    requires `PlannedObservationRequest.service_id`, and enforces the `TID251`
    transport boundary across all provider modules (including
    `generate_catalogue.py`);
  - source annotation snippets in `README.md` (#1131);
  - the documented Step 8 provider review gate (`0626a83d`).
- A trial `git merge-tree --write-tree origin/main origin/port/ie-opw`
  conflicts in 15 cross-provider files: `README.md`,
  `docs/assets/coverage-map.png`, `docs/station-metadata.md`, and 12 shared
  test modules (`test_catalogue_descriptor.py`, `test_catalogue_evidence.py`,
  `test_catalogue_origin_certification.py`, `test_catalogue_source_series.py`,
  `test_discovery.py`, `test_frequency.py`, `test_live_numeric_values.py`,
  `test_package.py`, `test_public_representative_source_series.py`,
  `test_station_metadata.py`, `test_station_metadata_areas.py`,
  `test_station_metadata_packaging.py`).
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
- **Transport boundary (`#1133` `TID251`):** `src/rivretrieve/_internal/providers/ie_opw/`
  contains no direct `httpx`, `requests`, `urllib`, or bare `HttpClient` usage.
- **External hydrological benchmarks:** EStreams v1.0 and GRDC-Caravan v0.6
  comparisons are complete and archived in `verification-evidence`.

## Required changes

### 1. Adopt `#1128` / `#1130` / `#1133` shared publisher request policy and planning contracts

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
  - Pass `service_policies=(_HYDRO_DATA_POLICY,)` to `ProviderDeclaration`.
  - Remove `fetch = staticmethod(fetch)` from `_Stages` (now forbidden by
    `tests/test_provider_architecture_contracts.py`).
- In `src/rivretrieve/_internal/providers/ie_opw/fetch.py`:
  - Set `service_id="ie_opw.hydro_data"` on every `PlannedObservationRequest`
    constructed by `IeOpwRequestPlanner.plan_observations(...)`.
  - **Keep** the `fetch(...)` helper in `fetch.py` delegating to
    `execute_planned_acquisition(...)` (matching all 19 other live providers
    migrated in `#1130`, including `ee_est` and `si_arso`, and keeping
    `verification-evidence/tests/source/test_ie_opw_retrieval.py` compatible
    without unnecessary VE test churn). Only `_Stages.fetch` in `declaration.py`
    is removed.
- Enroll `ie_opw` in `tests/test_provider_service_policies.py` where applicable
  so `rr.policy()`, routing, and sequential `1.0 s` recommendation behavior are
  covered by unit tests.
- Update `docs/providers/ie_opw.md` so its rate-limiting note accurately
  reflects the `1.0 s` sequential default operating recommendation under
  `rr.policy()`.

### 2. Sync `port/ie-opw` with `origin/main` and regenerate cross-provider artifacts

- First, linearly rebase `port/ie-opw` onto current `origin/main` (0 merge
  commits; push with `--force-with-lease`), resolving all cross-provider
  conflicts so `ee_est`, `si_arso`, and `ie_opw` are all present.
- Land the Section 1 (`#1128`/`#1130`/`#1133`) changes and cross-provider
  updates through a pull request targeting `port/ie-opw` (waiting for Thiago's
  explicit approval before merging that PR into `port/ie-opw`). If
  `origin/main` advances before final certification, perform a final linear
  rebase of `port/ie-opw` onto `origin/main` (`--force-with-lease`) before
  recording the acceptance receipt.
- Update and regenerate all cross-provider files:
  - Script-regenerated artifacts: `docs/assets/coverage-map.png` and
    `docs/_generated/reference-tables.md`;
  - Hand-updated prose and tests: `README.md` (**23 active providers across 22
    countries**, preserving `#1131` source annotation snippets),
    `docs/catalogue-provenance.md` (**24 enrolled providers across 23
    countries**, **twenty live providers**, including deferred `za_dws`),
    `docs/station-metadata.md`, and the 12 conflicted shared test files
    (including `tests/test_frequency.py`).
  - Confirm `docs/scripts/generate_station_catalogue.py` runs cleanly with
    `ie_opw` included.
- Keep `src/rivretrieve/_internal/providers/ie_opw/catalogue/` intact unless
  provenance or origin certification requires a rebuild through
  `verify.py --catalogue-inputs`.

### 3. Re-verify the updated `port/ie-opw` tip

Run and confirm passing on the final rebased `port/ie-opw` tip:

- `ruff format --check src tests scripts docs/scripts/coverage_map.py` and
  `ruff check src tests scripts docs/scripts/coverage_map.py`;
- `ty check src tests`;
- `scripts/generate_reference.py --check` and `scripts/check_lockfile_sources.py`;
- full `uv run pytest --logic-only` (including
  `tests/test_provider_architecture_contracts.py` and
  `tests/test_provider_service_policies.py`);
- required GitHub Actions CI checks;
- controlled `verify.py --catalogue-inputs` acceptance run covering the
  `ie_opw` test suite and catalogue origin/descriptor/metadata certification,
  with the acceptance receipt opened as a PR to `verification-evidence` `main`
  (and any VE `tests/source/test_ie_opw_retrieval.py` update if needed).

### 4. Manual verification notebook (`rivretrieve-review-notebooks`)

**After** sections 1–3 are in place on `port/ie-opw`, create and execute the
manual verification notebook against the updated branch:

- Create `ie_opw_review.ipynb` in the local review checkout
  (`RivRetrieve-review/notebooks/ie_opw_review.ipynb`) following the 20-section
  structure of recent review notebooks (e.g., `nl_rws_review.ipynb`).
- Cover `ie_opw`-specific behavior thoroughly:
  - Offline catalogue (`describe`, `products`, `find`, `pick`, `rr.metadata`,
    385 gauges, 0 `"unknown"` pairs);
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
