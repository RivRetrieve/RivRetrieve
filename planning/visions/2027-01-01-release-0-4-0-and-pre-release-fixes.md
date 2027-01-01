# Release 0.4.0 and Pre-Release Fixes

This is a standalone release-execution vision with no single parent discussion issue. Open referenced issues (`#1630`, `#1866`, `#870`) remain open upon publication of this vision (`#1808` is already closed); delivery of Step 1 below is intended to complete `#1630`.

## Desired Outcome

Execute the **`0.4.0` minor release end-to-end** from `main` in three sequential stages:

1. **Step 1 — Land pre-release dependency and build fixes on `main`:**
   - Raise the runtime `pyarrow` floor in `pyproject.toml` from `>=24.0.0` to `>=26.0.1` and refresh `uv.lock` to remediate critical Dependabot alert `#99` (`GHSA-9v8h-qqgm-4m35`, Brotli "Node2Shell").
   - Raise `uv_build` in `[build-system]` and `uv-build` in `[dependency-groups] dev` in `pyproject.toml` from `>=0.12.1,<0.13` to `>=0.14.0,<0.15` and refresh `uv.lock`, resolving issue `#1630` so uploaded source distributions use POSIX `pax` tar headers rather than GNU-style tar headers.
   - Verify locally and on `main` CI (`Test`, `Check Documentation`, `Check Lockfile`), and close `#1630` once merged.
2. **Step 2 — Cut and merge `release: prepare version 0.4.0`:**
   - Branch from freshly fetched `origin/main` strictly *after* Step 1 merges.
   - Bump `version = "0.3.2"` to `"0.4.0"` in `pyproject.toml` and update `uv.lock` cleanly (strictly a 2-file diff, no unrelated dependency churn, public PyPI URLs preserved).
   - Run all local release verification gates, open and merge the PR into `main`, and wait for `main` CI (`Test` locked + fresh, `Check Documentation`, `Check Lockfile`) to pass on the merged `0.4.0` commit.
3. **Step 3 — Publish GitHub Release `RivRetrieve 0.4.0` (`v0.4.0`) and monitor delivery:**
   - Publish a full (non-draft, non-prerelease) GitHub Release **`RivRetrieve 0.4.0`** on tag **`v0.4.0`**, pinned to the verified `main` commit SHA.
   - Publishing immediately triggers:
     - `.github/workflows/publish-pypi.yml`: (`test` (locked + fresh PyPI) + `build` in parallel) → `publish-pypi` (irreversible PyPI upload) → `deploy-docs` (live `RivRetrieve.github.io` update including Station Explorer, coverage map, `/providers/` directory, and SEO metadata);
     - **Zenodo's GitHub webhook**: archives the `v0.4.0` release tarball (applying `.gitattributes` and reading `CITATION.cff`) and mints a new version DOI under Concept DOI `10.5281/zenodo.25577404`.
   - Monitor `.github/workflows/publish-pypi.yml` until all jobs complete green, then hand off completion details and a brief Search Console reminder for the newly deployed `0.4.0` docs.

The maintainer explicitly authorized end-to-end execution across Steps 1–3 without an intermediate manual stop gate before merging the release PR or publishing `v0.4.0`.

## Repository and External Facts at Authoring Time

Inspected at `origin/main` (`590427ee`, version `0.3.2`) on 2027-01-01:

- **Repository health:** `main` CI workflows (`Test` locked + fresh PyPI, `Check Documentation`, `Check Lockfile`) are green on `590427ee`, there are no open PRs, and local guards (`scripts/generate_reference.py --check`, `docs/scripts/metadata_fields.py --check`, `scripts/check_lockfile_sources.py`) pass.
- **Dependabot alert `#99` (`pyarrow`, critical):** `GHSA-9v8h-qqgm-4m35` (Brotli out-of-bounds write / "Node2Shell"), vulnerable `>= 0.14.0, < 26.0.1`, first patched version `26.0.1`. `pyproject.toml` currently declares `pyarrow>=24.0.0` (`uv.lock` locks `24.0.0`); PyPI latest is `27.0.0` (already exercised cleanly by `Test` CI's fresh PyPI job). Precedent: `#1621` raised `pypdf>=7.2.0` prior to `0.3.0` for alert `#98`.
- **Dependabot alert `#97` (`pillow`, medium):** `GHSA-rr9w-vmjp-9cg9` (`<= 13.0.0`), dev-only transitive dependency via `matplotlib`, with no patched release available (`13.0.0` is latest on PyPI). Out of scope here.
- **Issue `#1630` (PyPI GNU tar headers warning on `rivretrieve-0.3.0.tar.gz`):**
  - Verified locally that `uv_build` `0.12.22` (pinned `>=0.12.1,<0.13` in `[build-system]` and `[dependency-groups] dev`) produces sdists with GNU tar headers (`raw magic[257:265] == b'ustar  \x00'`).
  - Verified directly against this repository that `uv-build==0.14.0` produces sdists with standard POSIX `pax` tar headers (`raw magic[257:265] == b'ustar\x0000'`, typeflag `'x'`).
- **User-facing changes since `v0.3.2` (`v0.3.2..origin/main`):**
  - **9 new providers** (43 → **52** built-in providers across 33 → **34** countries; South Africa newly added):
    - `be_hic` — Belgium (Flanders), Flanders Hydraulics Research — Hydrological Information Centre (HIC) (discharge, stage, water temperature; 259 stations)
    - `be_vmm` — Belgium (Flanders), Vlaamse Milieumaatschappij (VMM) — Waterinfo.be (discharge, stage, water temperature; 1,333 stations)
    - `de_berlin` — Germany (Berlin), Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU), Wasserportal Berlin (discharge, stage, water temperature; 118 stations)
    - `de_bw` — Germany (Baden-Württemberg), LUBW Landesanstalt für Umwelt Baden-Württemberg (UDO 4.0) (discharge, stage; 255 stations)
    - `de_nrw` — Germany (North Rhine-Westphalia), Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW) (discharge, stage; 251 stations; bulk download)
    - `de_sh` — Germany (Schleswig-Holstein), Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH) (discharge, stage; 514 stations)
    - `it_lombardia` — Italy (Lombardy), ARPA Lombardia — Servizio IdroNivoMeteoClima (discharge, stage; 80 stations; open, optional API key `IT_LOMBARDIA_APP_TOKEN`)
    - `it_umbria` — Italy (Umbria), Regione Umbria, Servizio Idrografico (discharge, stage; 52 stations; bulk download)
    - `za_iucma` — South Africa, Inkomati-Usuthu Catchment Management Agency (IUCMA) (discharge; 48 stations)
  - **Breaking API change — USGS provider rename & pure-WDFN migration (`#1664`):**
    - `usgs_nwis` renamed to `us_usgs`, migrating fully to WDFN and retiring legacy NWIS/WaterServices code.
  - **Breaking API change — First-class optional credentials (`#1652`):**
    - `rr.providers()` renames `credentials` to `required_credentials`, adds `optional_credentials`, and introduces `"open (anonymous)"` and `"open (keyed)"` access statuses (e.g., `us_usgs` with `USGS_API_KEY`, `it_lombardia` with `IT_LOMBARDIA_APP_TOKEN`).
    - Runtime 401/403 credential diagnostics and Station Explorer code generation updated accordingly.
  - **Cache & bundle upgrade note (`#1664`, `#1666`):**
    - Removing `publication_service` and `usgs_publication_service` from `src/rivretrieve/_internal/store/manifest.schema.json` (where `$defs.accumulated` enforces `additionalProperties: false`) and from `src/rivretrieve/_internal/export_bundle.py` (where selection and result bundle manifest validation enforces exact key-set equality) means existing `0.3.x` `fr_hubeau` **local caches and bundles** must be cleared (`rr.clear_cache("fr_hubeau")`) or re-exported, and existing `usgs_nwis` caches and bundles are superseded by `us_usgs`.
    - Shared observation-store (`11`/`12`) and bundle (`6`) format versions did not change; all other providers' format-11/12 local caches and format-6 bundles remain compatible.
  - **Internal architecture & discoverability improvements:**
    - Two-surface `ProviderPlugin` / `CatalogueBuildPlugin` contract migration across all built-in providers, removal of legacy shims and dead code, unified offline catalogue builds, and synthetic test harness (`#1648`–`#1666`).
    - Google Search indexing, `robots.txt`, Search Console verification file, `/providers/` directory page, per-page metadata/JSON-LD, and PyPI `keywords` / `[project.urls]` (`#1811`).
    - Shields.io Zenodo DOI badge in `README.md` (`#1635`).
- **Release mechanics & precedents:**
  - Prior release PRs (`#1196`, `#1297`, `#1623`, `#1625`, `#1629`) touch only `pyproject.toml` and `uv.lock`.
  - `.gitattributes` excludes `planning/` and `.claude/` from GitHub/Zenodo archives while keeping `CITATION.cff`.

## Settled Decisions and Execution Sequence

1. **Step 1 — Pre-release dependency & build fix PR on `main`:**
   - Branch from freshly fetched `origin/main`.
   - Update `pyproject.toml`:
     - `pyarrow>=26.0.1` in `[project.dependencies]`.
     - `uv_build>=0.14.0,<0.15` in `[build-system].requires` and `uv-build>=0.14.0,<0.15` in `[dependency-groups].dev`.
   - Refresh `uv.lock` targeting only the affected packages/resolutions, preserving public PyPI URLs (`https://pypi.org/simple` and `https://files.pythonhosted.org/`).
   - Verify locally (`uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`, `uv run --frozen --extra map pytest --logic-only`, `uv lock --check --default-index https://pypi.org/simple`, `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`, and `uv build --sdist --out-dir <temp-dir>` inspecting the generated `.tar.gz` to confirm POSIX `pax` tar headers: `ustar\x0000` / typeflag `x`).
   - Open PR against `main` (referencing `#1630` to close it on merge, and noting Dependabot alert `#99` / `GHSA-9v8h-qqgm-4m35`), wait for PR checks to pass, merge to `main`, and wait for `main` CI (`Test` locked + fresh, `Check Documentation`, `Check Lockfile`) to pass.
2. **Step 2 — Clean-cut `release: prepare version 0.4.0` PR:**
   - Branch from freshly fetched `origin/main` strictly *after* Step 1 is merged and green.
   - Bump `version = "0.3.2"` to `"0.4.0"` in `pyproject.toml` and refresh `uv.lock` without unrelated dependency churn (`git diff` strictly `pyproject.toml` and `uv.lock`, public PyPI URLs preserved).
   - Run all local release verification gates listed under *Externally Observable Evidence of Success*.
   - Open PR `release: prepare version 0.4.0` against `main`, confirm `Check Lockfile` passes, merge to `main`, and wait for all `main` CI workflows (`Test` locked + fresh, `Check Documentation`, `Check Lockfile`) to finish green on the merged `0.4.0` commit before tagging/releasing.
3. **Step 3 — Publish GitHub Release `RivRetrieve 0.4.0` (`v0.4.0`) and monitor:**
   - Re-verify `v0.3.2..HEAD` on `main` right before publishing so any intervening commits are accurately reflected.
   - Publish a **full** GitHub Release explicitly pinned via `--target <verified-main-sha>`:
     - Tag: `v0.4.0`
     - Title: `RivRetrieve 0.4.0`
     - `prerelease`: **false**
     - `draft`: **false**
   - Release notes follow the `v0.3.0` / `v0.2.0` minor-release structure:
     - Short opening summary (9 new providers → 52 providers across 34 countries, adding South Africa; `us_usgs` rename; first-class optional credentials; plugin architecture; docs/SEO & PyPI metadata; `pyarrow>=26.0.1` security floor; PAX sdist compliance).
     - **New providers** Markdown table (provider, country, agency, quantities, stations).
     - **Breaking changes & upgrade notes** (`usgs_nwis` → `us_usgs`; `rr.providers()` `required_credentials` / `optional_credentials` and access states; `fr_hubeau` `0.3.x` local caches and bundles requiring `rr.clear_cache("fr_hubeau")` / re-export alongside `usgs_nwis` caches/bundles, while all other providers' format-11/12 caches and format-6 bundles remain compatible; `pyarrow>=26.0.1` for `GHSA-9v8h-qqgm-4m35`).
     - **Other highlights** (provider plugin architecture & shim removal, Google Search indexing / `/providers/` directory / PyPI metadata, Shields.io Zenodo badge, PAX sdist headers).
     - Full changelog compare link (`https://github.com/RivRetrieve/RivRetrieve/compare/v0.3.2...v0.4.0`).
   - Monitor `.github/workflows/publish-pypi.yml` until all jobs (`test`, `build`, `publish-pypi`, `deploy-docs`) succeed.
   - In the final completion report, include the release URL, workflow run URL, confirmation that `#1630` is closed, and a brief reminder to submit `sitemap.xml` / inspect live URLs / request indexing in Google Search Console for the newly deployed `0.4.0` docs (GitHub repository topics and Search Console verification files were already completed under `#1808`).

## Scope Boundaries and Explicit Exclusions

- **Deferred past `0.4.0` (do not implement or bundle):**
  - `#1866` (`fetch_padding` / store-scan padding rationalization).
  - In-progress or backlog provider ports (`de_ni`, `pa_acp`, `it_fvg`, etc.).
  - Dependabot alert `#97` (`pillow`, dev-only, no patched release available).
  - GitHub issue housekeeping (such as refreshing `#870`).
  - Manual Google Search Console browser steps (`sitemap.xml` submission / URL inspection / indexing requests).
- **No TestPyPI dry run:** `main` already runs locked + fresh PyPI CI, and `publish-pypi.yml` re-runs `test.yml` before uploading.
- **Do not touch** `tests/typecheck/nominal_window_misuse.py`.
- **Preserve unrelated local state:** Do not commit or delete unrelated untracked files (such as `landing/`) or stale local `dist/` files; run `uv build` cleanly into an isolated output directory when verifying locally.

## Constraints and Implementation Discretion

- Follow `AGENTS.md`: use `uv` exclusively; behind a private package mirror pass `--frozen` for routine `uv sync`/`uv run` and ensure `uv.lock` contains only public PyPI URLs (`https://pypi.org/simple` and `https://files.pythonhosted.org/`) after dependency updates.
- Follow `github-writing` for PR bodies, closing notes, and GitHub Release notes.
- **Open to the implementing agent:**
  - Whether `pyarrow>=26.0.1` and `uv_build>=0.14.0,<0.15` land in one combined Step 1 PR or two small PRs before Step 2.
  - Exact branch names, commit phrasing, PR wording, and Markdown phrasing of the `v0.4.0` release notes.
  - Standard merge strategy permitted by the repository.

## Externally Observable Evidence of Success

1. **Step 1 complete on `main`:**
   - `pyproject.toml` declares `pyarrow>=26.0.1` and `uv_build>=0.14.0,<0.15` (plus `uv-build>=0.14.0,<0.15` in `dev`), `uv.lock` resolves `pyarrow >= 26.0.1` and `uv-build >= 0.14.0,<0.15` from public PyPI URLs only, and `main` CI (`Test` locked + fresh, `Check Documentation`, `Check Lockfile`) passes.
   - Built `.tar.gz` sdist uses POSIX `pax` tar headers (`ustar\x0000`, typeflag `x`), and issue `#1630` is closed.
2. **Step 2 local verification gates pass on the `release: prepare version 0.4.0` branch (diff strictly `pyproject.toml` + `uv.lock`):**
   - `uv run --frozen ruff format --check`
   - `uv run --frozen ruff check`
   - `uv run --frozen ty check src`
   - `uv run --frozen --extra map pytest --logic-only`
   - `uv run --frozen python scripts/generate_reference.py --check`
   - `uv run --frozen python docs/scripts/metadata_fields.py --check`
   - `uv lock --check --default-index https://pypi.org/simple`
   - `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`
   - `uv build` (into a clean temp/out directory) confirming:
     - sdist `.tar.gz` uses POSIX `pax` tar headers (`ustar\x0000`, typeflag `x`);
     - isolated wheel import smoke check confirms `rivretrieve.__version__ == "0.4.0"` and `len(rivretrieve.providers()) == 52`.
   - `git archive HEAD` check confirming `CITATION.cff` is included and `planning/` and `.claude/` are excluded.
3. **Step 2 merged and green on `main`:**
   - PR `release: prepare version 0.4.0` passes `Check Lockfile`, is merged into `main`, and all `main` CI workflows (`Test`, `Check Documentation`, `Check Lockfile`) pass on the merged `0.4.0` commit.
4. **Step 3 complete:**
   - GitHub Release `RivRetrieve 0.4.0` (`v0.4.0`) is published as a non-draft, non-prerelease release pinned to the verified `0.4.0` commit on `main`.
   - Triggered `.github/workflows/publish-pypi.yml` succeeds across `test`, `build`, `publish-pypi`, and `deploy-docs`.
   - Final report provides the release URL, workflow run URL, `#1630` closure confirmation, and Search Console indexing reminder.

## Material Risks and Caveats

- **Irreversible release actions:** Publishing `v0.4.0` permanently uploads `rivretrieve==0.4.0` to PyPI, deploys `RivRetrieve.github.io`, and triggers Zenodo DOI minting. Never publish `v0.4.0` before Steps 1 and 2 are both merged and `main` CI is green on the exact target commit.
- **Pre-release flag suppresses Zenodo:** Marking `v0.4.0` as a prerelease or draft suppresses Zenodo archiving. Verify `prerelease: false` and `draft: false`.
- **Local `uv` vs. `uv_build` version:** If the local `uv` binary is older than `0.14.0` (authoring environment had `uv 0.12.1`), `uv build` falls back to an isolated PEP 517 build environment installing `uv_build>=0.14.0,<0.15`; verify the generated `.tar.gz` tar header bytes directly rather than assuming the build backend version.
