# Prepare 0.2.1 Release, Pre-Release Fixes, and Issue Housekeeping

- **Type:** Standalone release-preparation vision (no single parent discussion issue).
- **Referenced issues (neutral):** #931, #872, #263, #334, #347, #355, #874, #570, #926, #870 (in scope for implementation); #1201, #1159, #602, #969, #212 (explicitly deferred past 0.2.1).
- **Publication relationship:** Publishing this vision document leaves all referenced issues open and unchanged.

## Desired Outcome

Prepare RivRetrieve for a clean `0.2.1` patch release on top of the post-`0.2.0` core-engine improvements already on `main`:

1. Land the two small remaining pre-`0.2.1` fixes on `main` (`#931` and `#872`).
2. Complete GitHub issue housekeeping for issues already resolved or superseded by `main`, relabel `#926` (`jp_mlit`) as a parked `provider:port`, and refresh the provider-ports tracker (`#870`).
3. Open a verified `release: prepare version 0.2.1` PR against `main` (bumping `0.2.0` to `0.2.1` in `pyproject.toml` and `uv.lock`) with all local and CI gates green, and present drafted `v0.2.1` GitHub Release notes for maintainer approval.
4. **Hard stop gate:** Do **not** merge the `0.2.1` release PR or publish the `v0.2.1` GitHub Release (or push tag `v0.2.1`) without explicit maintainer approval, because publishing a GitHub Release immediately triggers `.github/workflows/publish-pypi.yml` (irreversible PyPI upload + live `RivRetrieve.github.io` deployment).

## Verified Repository Facts (as of `main` `5df26fb7`, version `0.2.0`)

- **Version & manifest:**
  - `pyproject.toml` (`line 3`) is at `version = "0.2.0"` — the only source file hardcoding `"0.2.0"` aside from `uv.lock`.
  - `src/rivretrieve/_internal/provider_manifest.py` (`BUILTIN_PROVIDER_IDS`) lists **29** providers across 28 countries (`ar_ina`, `at_ehyd`, `au_bom`, `ba_fhmzbih`, `be_wal`, `bg_nimh`, `br_ana`, `ca_eccc`, `ch_foen`, `cl_dga`, `co_ideam`, `cz_chmi`, `de_pegelonline`, `dk_vanda`, `ee_est`, `fi_syke`, `fr_hubeau`, `fr_hydroportail`, `ie_opw`, `it_arpae`, `lt_lhmt`, `nl_rws`, `no_nve`, `pe_senamhi`, `pl_imgw`, `si_arso`, `th_thaiwater`, `uk_nrfa`, `usgs_nwis`). `jp_mlit` was removed in `bc87e613` and the unregistered `za_dws` placeholder was removed in `551e1cbc` (`#1228`).
- **Issue `#931` (`perf(usgs_nwis)`):**
  - Nearly all items in `#931` are already delivered on `main`:
    - `src/rivretrieve/_internal/transport.py` pools thread-local `_RequestsSession` instances (`HTTPAdapter(pool_connections=16, pool_maxsize=32)`) via `HttpClient._session`.
    - `src/rivretrieve/_internal/driver/windows.py` and `src/rivretrieve/_internal/engine.py` vectorize window clipping/validation via Polars (`WindowFactPreparation.window_keep_mask`) and support `WindowDeclaration.fetch_padding`.
    - Duplicate `parse()` between provider `fetch.py` and the shared driver is eliminated; `src/rivretrieve/_internal/providers/usgs_nwis/parse.py` memoizes `source_series` (`acc.series_cache` / `acc.facts_cache`); `src/rivretrieve/_internal/providers/usgs_nwis/declaration.py` and `fetch.py` use `page_size=50_000` and row-budgeted multi-station batching (`batch_size=50`).
  - **Single remaining defect:** `src/rivretrieve/_internal/providers/usgs_nwis/config.py` (`_CONTINUOUS_WINDOW`, lines 135–141) declares `WindowDeclaration(granularity=WindowGranularity("capped-span"), size=365, rendering=WindowRenderingVocabulary.ISO_INSTANT, stop_convention=StopConvention.INCLUSIVE)` without `fetch_padding=timedelta(0)`. As a result, a 365-day continuous USGS request still pads by `±2d` (369 days) and splits into 2 windows. Seven other providers (`bg_nimh`, `br_ana`, `de_pegelonline`, `ee_est`, `ie_opw`, `it_arpae`, `si_arso`) already declare `fetch_padding=timedelta(0)`.
  - `tests/test_usgs_continuous_cache_axis.py::test_public_yearly_acquisition_bounds_include_padding_and_leap_day` (lines 269–312) currently asserts the `±2d` padded spans (`2000-01-01..2000-12-30`, `2000-12-31..2001-12-30`, `2001-12-31..2002-01-03`) for `start="2000-01-03", end="2002-01-01"`.
- **Issue `#872` (`metadata_fields.py` drift guard):**
  - `docs/scripts/metadata_fields.py` maintains the "Fields by provider" table in `docs/station-metadata.md` between `<!-- fields-by-provider:start -->` and `<!-- fields-by-provider:end -->`, but only supports bare print and `--write` (no `--check`).
  - `docs/hooks.py::on_pre_build` (`line 29`) runs `scripts/generate_reference.py --check` before every docs build, but does not invoke `docs/scripts/metadata_fields.py`.
  - As of `5df26fb7`, `docs/station-metadata.md` has zero drift relative to `docs/scripts/metadata_fields.py`.
- **Issue audit findings on `main`:**
  - `#263`: `fr_hubeau` now captures `surface_bv` (`km²`, 5,163 values + 1,279 `source_null`) and `altitude_site`; `ch_foen` now captures `Catchment size` (`km2`, 235 values).
  - `#334` (`au_bom`, merged in `#1015`; `#698` closed; `CALENDAR_MONTH` clipping implemented in `physical_window.py` & `driver/windows.py`), `#347` (`uk_nrfa`, merged in `#1139`), `#355` (`nl_rws`, merged on `main`, 689 stations), and `#874` (`de_pegelonline`, merged in `#1154`) are all live in `BUILTIN_PROVIDER_IDS`.
  - `#570` ("Quantity accordion not showing up") predates the `web/station-explorer` rewrite (`41afaff8` / `#1110`); `web/station-explorer/src/components/FilteringTab.tsx` (`lines 128–140`) renders `Quantity` as an always-visible `<input list>` above `<details><summary>More filters</summary>`.
  - `#926` (`jp_mlit` Next.js 404 / HTTP 403 / `robots.txt` disallow): `jp_mlit` was removed from `main` in `bc87e613`.
  - `#870` ("Provider ports: overview and running tracker"): the "Implemented providers on `main`" list still reports 19 providers and still lists `jp_mlit` instead of the current 29 providers in `BUILTIN_PROVIDER_IDS`.
- **Release workflow reference (`v0.2.0` PR `#1196`, `.github/workflows/publish-pypi.yml`, `.github/workflows/check-lockfile.yml`):**
  - Prior release PRs (`#1196`, `#935`) contain only the version bump in `pyproject.toml` and `uv.lock` on top of already-merged fixes on `main`.
  - `.github/workflows/check-lockfile.yml` runs `uv lock --check --default-index https://pypi.org/simple` and `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`.
  - `.github/workflows/publish-pypi.yml` builds and publishes to PyPI and deploys docs to `RivRetrieve.github.io` automatically on `release: [published]`.

## Settled Decisions and Workstreams

### Workstream A — Pre-Release Fixes (land on `main` before the `0.2.1` release PR)

1. **USGS continuous zero fetch padding (`#931`):**
   - Set `fetch_padding=timedelta(0)` on `_CONTINUOUS_WINDOW` in `src/rivretrieve/_internal/providers/usgs_nwis/config.py` (safe because USGS continuous queries use `ISO_INSTANT` UTC timestamps).
   - Update `tests/test_usgs_continuous_cache_axis.py` (including `test_public_yearly_acquisition_bounds_include_padding_and_leap_day` and any other affected tests) and ensure explicit regression coverage that a 365-day continuous USGS request stays in a single HTTP window (no `±2d` padding split) while multi-year leap-day partitioning and cache reuse remain verified.
   - Mark `#931` as closed with a concise summary once merged to `main`.
2. **Station-metadata table drift guard (`#872`):**
   - Add a `--check` mode to `docs/scripts/metadata_fields.py` (mutually exclusive with `--write`) that compares the generated table against the committed section between `<!-- fields-by-provider:start -->` and `<!-- fields-by-provider:end -->` in `docs/station-metadata.md`, exiting `0` when in sync and non-zero with a clear diagnostic on drift (or missing markers).
   - Wire `subprocess.run([sys.executable, str(REPO_ROOT / "docs/scripts/metadata_fields.py"), "--check"], check=True)` into `docs/hooks.py::on_pre_build` right next to `scripts/generate_reference.py --check`.
   - Add focused test coverage (e.g., in `tests/test_documentation.py`) exercising both clean and drifted `--check` runs.
   - Mark `#872` as closed with a concise summary once merged to `main`.

### Workstream B — GitHub Issue Housekeeping

- Close clearly-resolved/superseded issues with concise factual comments: `#263`, `#334`, `#347`, `#355`, `#874`, `#570` (plus `#931` and `#872` once Workstream A merges).
- **Relabel `#926` (`jp_mlit`)** with `provider:port` and keep it **open** as a parked/blocked port lead (add a concise comment noting `jp_mlit` was removed from `main` in `bc87e613` and this issue remains open as a blocked re-port lead). Leave `#926` open.
- **Refresh `#870` (Provider ports tracker):** Fetch the latest `#870` issue body immediately before editing so concurrent updates are preserved. Update the "Implemented providers on `main`" section from 19 to all **29** providers in `BUILTIN_PROVIDER_IDS` (removing `jp_mlit` from implemented; moving `au_bom`, `be_wal`, `bg_nimh`, `cl_dga`, `de_pegelonline`, `ee_est`, `ie_opw`, `it_arpae`, `nl_rws`, `si_arso`, and `uk_nrfa` to implemented), and park `jp_mlit` (`#926`) under Group 5 (externally blocked).

### Workstream C — Prepare `0.2.1` Release PR and Draft Release Notes (Hard Stop Before Merge/Publish)

- Branch from updated `main` (after Workstream A merges), bump `version = "0.2.0"` to `"0.2.1"` in `pyproject.toml`, and update `uv.lock` (preserving public PyPI URLs).
- Run every local release verification gate listed below.
- Open PR `release: prepare version 0.2.1` against `main` containing only `pyproject.toml` and `uv.lock` (matching `#1196`), and wait for the `check-lockfile` PR CI check to pass.
- Draft concise, accurate `v0.2.1` GitHub Release notes covering user-facing core-engine improvements, bug fixes, and documentation/tooling updates since `v0.2.0` (`v0.2.0..HEAD` plus `#931` and `#872`, matching the tone and structure of the `v0.2.0` release notes).
- **HARD STOP GATE:** Present the green `release: prepare version 0.2.1` PR and drafted `v0.2.1` release notes to the maintainer for explicit approval. Do **not** merge the release PR, push tag `v0.2.1`, or create/publish the `v0.2.1` GitHub Release during implementation.

## Scope Boundaries and Explicit Exclusions

- **Deferred past `0.2.1` (do not implement or close):**
  - `#1201` (private catalogue origin certification — item 4 is coupled with `port/ie-epa` / `#1202` and `verification-evidence#210`; items 2–3 require a separate policy decision on byte vs. content equality for parquet rebuilds).
  - `#1159` (observation-store manifest v13 format redesign).
  - `#602` (provider-specific station metadata).
  - `#969` (documented missing-value placeholders).
  - `#212` (kept open as historical `za_dws` notes alongside `#1218`).
  - All active/backlog provider ports (`ie_epa`, `de_bayern`, `uk_ea`, etc.) and provider coverage/API issues (`#417`, `#265`, `#275`, `#292`, `#402`, `#294`, `#314`, `#407`, `#542`, `#1024`, `#1203`).
- Do not modify `docs/assets/camels-us-daily.png` (explicitly noted as unrelated lower-priority work in `#872`).
- Do not modify `tests/typecheck/nominal_window_misuse.py`.

## Constraints and Implementation Discretion

- Follow `AGENTS.md`: use `uv` exclusively; if behind a private mirror pass `--frozen` for routine `uv sync`/`uv run` and rewrite `uv.lock` back to public PyPI URLs (`https://pypi.org/simple` and `https://files.pythonhosted.org/`) after bumping the version.
- Follow `test-first-development` for Workstream A and `github-writing` for all PRs, issue comments, and release notes.
- **Open to the implementing agent:**
  - Whether `#931` and `#872` land in one combined pre-release PR or two small PRs prior to `release/0.2.1`.
  - Exact CLI error wording, diff formatting, and test names for `docs/scripts/metadata_fields.py --check`.
  - Exact sectioning and phrasing of the drafted `v0.2.1` release notes.

## Externally Observable Evidence of Success

1. **Workstream A (`#931` & `#872`) merged on `main`:**
   - `uv run pytest --logic-only tests/test_usgs_continuous_cache_axis.py tests/test_usgs_observation_acquisition.py` passes; a 365-day continuous USGS request issues 1 HTTP window (not 2); `#931` is closed.
   - `uv run python docs/scripts/metadata_fields.py --check` exits `0` on clean `docs/station-metadata.md`, exits non-zero on drift (covered by automated test), `docs/hooks.py::on_pre_build` invokes it, and `#872` is closed.
2. **Workstream B (Issue housekeeping) complete:**
   - `#263`, `#334`, `#347`, `#355`, `#874`, `#570` are closed with concise factual notes.
   - `#926` remains `OPEN` with label `provider:port`.
   - `#870` accurately lists all 29 implemented providers in `BUILTIN_PROVIDER_IDS` and parks `jp_mlit` (`#926`) under Group 5.
3. **Workstream C (`0.2.1` release PR) green and stopped at approval gate:**
   - Release PR `release: prepare version 0.2.1` is open against `main` with only `pyproject.toml` (`version = "0.2.1"`) and `uv.lock` changed.
   - All local verification gates pass on the release branch:
     - `uv run pytest --logic-only`
     - `uv run ruff check`
     - `uv run ruff format --check`
     - `uv run ty check src`
     - `uv run python scripts/generate_reference.py --check`
     - `uv run python docs/scripts/metadata_fields.py --check`
     - `uv lock --check --default-index https://pypi.org/simple`
     - `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`
     - `uv build` + isolated wheel import smoke check confirming `rivretrieve.__version__ == "0.2.1"` and `len(rivretrieve.providers()) == 29`.
   - GitHub Actions `check-lockfile` passes on the release PR.
   - Release PR remains unmerged and `v0.2.1` GitHub Release remains unpublished, with drafted release notes delivered to the maintainer for approval.
