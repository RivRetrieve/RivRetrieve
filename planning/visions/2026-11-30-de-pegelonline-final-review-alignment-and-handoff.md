# `de_pegelonline` Final Review Alignment, Manual Verification, and Handoff

## Context and Links

- **Associated Step 8 issue:** [RivRetrieve/RivRetrieve#1023](https://github.com/RivRetrieve/RivRetrieve/issues/1023) (*PEGELONLINE provider port: 8. Final review*) — this vision **does not complete or close `#1023`**; it prepares the aligned branch, executed manual verification notebook, and draft PR handoff so Frederik can perform the final inspection and merge into `main`.
- **Provider coordination issue:** [RivRetrieve/RivRetrieve#874](https://github.com/RivRetrieve/RivRetrieve/issues/874) (tracked in the provider-ports tracker [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)). All seven prerequisite Efforts (`#1016`–`#1022`) are closed and merged into `port/de-pegelonline`.
- **Explicitly out of scope:** [RivRetrieve/RivRetrieve#1024](https://github.com/RivRetrieve/RivRetrieve/issues/1024) (PEGELONLINE's undocumented `/gast/download/prepare` historical archive). Leave `#1024` untouched as a separate future maintainer decision, per the Step 1 scope settled in `#874`.
- **Review notebooks repository:** [thiagovmdon/rivretrieve-review-notebooks](https://github.com/thiagovmdon/rivretrieve-review-notebooks).

## Desired Outcome

Bring `port/de-pegelonline` fully up to date with `origin/main`'s current engine, catalogue, request-policy, and documentation contracts; verify the live provider end-to-end via an executed manual review notebook; and deliver a clean **draft pull request** (`port/de-pegelonline` → `main`) ready for Frederik's final inspection and merge.

Why this matters: `port/de-pegelonline` was last synced with `main` on 2026-11-25 (`#1045`). Since then, multiple providers (`ee_est`, `si_arso`, `uk_nrfa`, `ie_opw`, `be_wal`) and several cross-cutting architecture changes (`#1094`, `#1128`/`#1130`, `#1134`/`#1146`, `#1137`/`#1145`, `#1131`) landed on `main`. Delivering `de_pegelonline` already aligned to `main` — with a fresh manual live-API check — lets Frederik inspect a clean diff without rebasing or fixing stale contracts.

## Repository Facts Observed at Authoring Time

- `port/de-pegelonline` HEAD is `8d239105` (after `#1089`, Step 7 user documentation); `origin/main` is at `d3e92818` (25 built-in providers after `be_wal` `#1149`; fetch fresh `origin/main` before starting in case additional providers have merged).
- At authoring time, merging `origin/main` into `port/de-pegelonline` conflicts in `README.md`, `docs/README.md`, `mkdocs.yml`, `src/rivretrieve/_internal/catalogues/artifact.py`, and `tests/test_frequency.py`.
- `src/rivretrieve/_internal/providers/de_pegelonline/declaration.py` still uses eager `LiveStages(stages=_Stages)` with no `request_planner` and no `service_policies`.
- `src/rivretrieve/_internal/providers/de_pegelonline/catalogue/format.json` is still `{"catalogue_format_version": 2}` with `source_series.json` instead of columnar v3 (`physical_facts.parquet`, `source_series.parquet`). Its `provenance.json` pins retained inputs from `de_pegelonline-2026-11-25-v1` in `RivRetrieve/verification-evidence` (`2e0183a2`).
- `src/rivretrieve/_internal/providers/de_pegelonline/series.py` already emits canonical ISO 8601 frequencies (`canonicalize_frequency(f"PT{equidistance}M")`, `#1032`).
- Local workspace layout: `RivRetrieve`, `RivRetrieve-review`, `rivretrieve-review-notebooks`, and `RivRetrieve-evidence` (local checkout of `RivRetrieve/verification-evidence`) sit as sibling directories in the same parent workspace directory.
- No `de_pegelonline_review.ipynb` exists yet in `RivRetrieve-review/notebooks/` or `rivretrieve-review-notebooks/notebooks/`.
- Reference examples of the exact `main` alignment pattern exist on `main` in `ie_opw` commits `e6cd1b1a`, `2e24cd79`, and `a715a34e`.

## Scope and Settled Decisions

### 1. Align `port/de-pegelonline` with `origin/main`

All code, catalogue, test, and documentation updates live on `port/de-pegelonline`:

- **Merge fresh `origin/main` into `port/de-pegelonline`** and resolve all merge conflicts cleanly without dropping `de_pegelonline` or newly merged `main` providers.
- **Shared source request planning (`#1094`):** Migrate `de_pegelonline/fetch.py` and `declaration.py` to a `PegelOnlineRequestPlanner`, preserving all settled Step 4 semantics:
  - Independent per-station × product × window requests to `/stations/{uuid}/{shortname}/measurements.json` for `W`, `Q`, `WT`, `TRM`, `TRM_WT`.
  - DST-aware `Europe/Berlin` ISO-8601 `start`/`end` instants (never omitting `start`, which would silently truncate to 10 days).
  - `StopConvention.INCLUSIVE` and `HTTP 200 []` → `OutcomeStatus.EMPTY` without pre-clipping retention bounds.
- **Shared publisher service policy (`#1128` / `#1130`):** Declare a `PublisherServicePolicy` for PEGELONLINE REST API v2 in `de_pegelonline/declaration.py` using a conservative, user-overridable polite default matching comparable unauthenticated European public REST providers on `main` (e.g., `ie_opw`, `ch_foen`, `fr_hubeau`), noting that WSV/ITZBund publishes no explicit numeric rate limit. Enroll `de_pegelonline` in `tests/test_provider_service_policies.py` (updating the built-in provider count to `origin/main` count + 1).
- **Columnar v3 catalogue and lazy declaration (`#1134` / `#1146`):**
  - Convert `de_pegelonline/declaration.py` to `LiveStages(stages_loader=...)` and enroll `de_pegelonline` in `tests/test_catalogue_lazy_pushdown.py`.
  - Rebuild the packaged `de_pegelonline` catalogue to `catalogue_format_version: 3` (`physical_facts.parquet`, `source_series.parquet` replacing `source_series.json`, updated `croissant.json` and `provenance.json`) from the retained `de_pegelonline-2026-11-25-v1` inputs, and align `tests/test_catalogue_origin_certification.py`.
  - Confirm `tests/test_frequency.py` and the rebuilt v3 catalogue satisfy `#1032` canonical ISO 8601 frequencies.
- **Documentation and provider-count regeneration (`#1137` / `#1145` / `#1131`):**
  - Update `docs/providers/de_pegelonline.md`, `README.md`, `docs/README.md`, `docs/_generated/reference-tables.md`, `docs/catalogue-provenance.md`, `docs/assets/coverage-map.png`, and `mkdocs.yml` to match `main`'s columnar v3 documentation conventions and updated built-in provider count (`origin/main` count + 1) while preserving all Step 7 `de_pegelonline` facts.

### 2. Create and Execute the Manual Verification Notebook

- Create `de_pegelonline_review.ipynb` in the local `RivRetrieve-review/notebooks/` checkout (never committed to `RivRetrieve`) following the standard review notebook structure used by recent ports (e.g., `ie_opw_review.ipynb`, `be_wal_review.ipynb`).
- Execute the notebook end-to-end against the **aligned `port/de-pegelonline` code** (not another branch checked out in `RivRetrieve-review`) and live PEGELONLINE REST API v2, covering:
  - Catalogue inspection (`stations`, `products`, `station_metadata`, provenance, and lazy pushdown behavior).
  - Live retrieval across all five products (`W`, `Q`, `WT`, `TRM`, `TRM_WT`).
  - Vertical-datum and unit handling (`cm` ÷ 100 to metres referenced to gauge zero `PNP` vs `m+NN` / `m+PNP` unscaled).
  - `Europe/Berlin` timestamp handling, declared source annotations, cross-border and coastal (`NORDSEE`/`OSTSEE`) gauges, bundle save/load round-trip, and hydrograph plots.
  - **Live raw-REST-JSON vs `rivretrieve` spot-check** on 2–3 representative active stations covering `cm`, `m+NN`, `Q`, and `TRM` so Frederik can verify value-for-value agreement directly from the saved notebook outputs.
- **Explicit 31-day expiry notice:** State prominently in the notebook (and in the draft PR handoff summary) that PEGELONLINE REST API v2 serves only a **rolling ~31-day retention window** — therefore no CAMELS-DE temporal overlap exists (as recorded in `#874`), and **the executed live verification and raw-JSON spot-check outputs in this notebook will become outdated and non-reproducible against the live API after ~31 days**.
- Sync the executed notebook into `rivretrieve-review-notebooks/notebooks/de_pegelonline_review.ipynb`, add its row to `rivretrieve-review-notebooks/README.md`, and push `rivretrieve-review-notebooks`.

### 3. Deliver Draft PR to Frederik

- Push all verified alignment commits to `port/de-pegelonline`.
- Open a **draft pull request** (`port/de-pegelonline` → `main`) with a concise handoff summary for Frederik covering:
  - What `main` contracts were adopted (`#1094`, `#1128`/`#1130`, `#1134`/`#1146`, `#1137`/`#1145`, updated provider docs/map).
  - Verification summary (passing test suite + link/pointer to `de_pegelonline_review.ipynb` in `rivretrieve-review-notebooks`, including the 31-day expiry caveat).
  - Neutral references only to `#1023` and `#874`.

## Constraints and Exclusions

- **Do not merge** the `port/de-pegelonline` → `main` PR (or any PR without explicit per-PR approval). Frederik owns final inspection and merge into `main`.
- **Do not modify GitHub issue state** (no closing, reopening, relabeling, or `Closes`/`Fixes`/`Resolves` keywords for `#1023`, `#874`, `#870`, or `#1024`).
- **Do not add `Claude-Session` trailers** to any commit or PR.
- **Do not commit review notebooks** into `RivRetrieve`.
- **Do not implement `#1024`** (`/gast/download/prepare`) or alter the Step 1 scope decisions in `#874` (REST API v2 only, `uuid` station IDs, no river/sea or cross-border curation, 23 non-hydrological stations dropped).

## Externally Observable Evidence of Success

1. `port/de-pegelonline` merges fresh `origin/main` cleanly and passes the `RivRetrieve` test suite, including:
   - All `tests/test_de_pegelonline_*.py` tests.
   - `tests/test_provider_service_policies.py` (all built-in providers including `de_pegelonline`).
   - `tests/test_catalogue_lazy_pushdown.py`.
   - `tests/test_catalogue_origin_certification.py` (verified v3 catalogue rebuild from retained inputs).
   - `tests/test_discovery.py`, `tests/test_frequency.py`, and provider architecture/documentation contract tests.
2. `de_pegelonline/catalogue/format.json` reports `catalogue_format_version: 3` with `physical_facts.parquet` and `source_series.parquet` (no `source_series.json`).
3. `rivretrieve-review-notebooks/notebooks/de_pegelonline_review.ipynb` is saved with executed outputs (including the 2–3 station live raw-JSON spot-check and the 31-day expiry notice) and listed in `rivretrieve-review-notebooks/README.md`.
4. A **draft PR** from `port/de-pegelonline` → `main` is open on GitHub with no auto-closing keywords and a clear handoff summary for Frederik.

## Open to Implementation

- Exact `PublisherServicePolicy` parameter values (`service_id`, `minimum_interval_seconds`, `max_in_flight`, `notes`) chosen to match `main`'s conventions for comparable unauthenticated European REST providers.
- Internal helper layout of `PegelOnlineRequestPlanner` and corresponding unit-test updates.
- Specific 2–3 active station UUIDs chosen at execution time for the live raw-JSON spot-check (selected to cover `cm`, `m+NN`, `Q`, and `TRM` within the current rolling 31-day window).
