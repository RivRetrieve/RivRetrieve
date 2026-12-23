# Release 0.3.0 and Zenodo Archiving

This is a standalone release-execution vision with no associated GitHub issue.

## Desired Outcome

Execute Steps 1 and 2 of the `0.3.0` release and Zenodo archiving workflow cleanly from `main`:

1. **Step 1 — Merge PR `#1608`** (`chore: add CITATION.cff and exclude planning/ and .claude/ from release archives`) into `main` so citation metadata and GitHub/Zenodo archive exclusions are present in the tagged `v0.3.0` source tarball.
2. **Step 2 — Cut and publish `0.3.0`**: open and merge a clean-cut `release: prepare version 0.3.0` PR (`pyproject.toml` + `uv.lock` only) after full local and CI verification, then publish the full (non-prerelease, non-draft) GitHub Release **`RivRetrieve 0.3.0`** on tag **`v0.3.0`**. Publishing immediately triggers:
   - `.github/workflows/publish-pypi.yml`: (`test` (locked + fresh PyPI) + `build` in parallel) → `publish-pypi` (irreversible PyPI upload) → `deploy-docs` (live `RivRetrieve.github.io` update including Station Explorer and coverage map);
   - **Zenodo's GitHub webhook**: archives the `v0.3.0` release tarball (applying `.gitattributes` and reading `CITATION.cff`) and mints the Concept + Version DOIs (~2–5 min).
3. **Post-release handoff (Step 3, out of scope here):** Once `v0.3.0` is published and the release workflow succeeds, report completion so Frederik can share **Can manage** access on the minted Zenodo record and drop the Concept DOI for the follow-up citation/README PR.

The maintainer explicitly approved PR `#1608` as-is, confirmed Zenodo is enabled, and authorized the implementing agent to execute Steps 1 and 2 end-to-end without intermediate manual stop gates.

## Repository and External Facts at Authoring Time

Inspected at `origin/main` (`d9bc8eb7`, version `0.2.1`) on 2026-12-23:

- **Zenodo prerequisite confirmed:** Frederik Kratzert (repository admin) confirmed on 2026-12-23 (15:54 CET) that he granted Zenodo OAuth access and switched the Zenodo **Account → GitHub** toggle **ON** for `RivRetrieve/RivRetrieve`. (`gh api repos/RivRetrieve/RivRetrieve/hooks` returns `404` for non-admin accounts and is not expected to be readable from a `push`-only token.)
- **PR `#1608` (`chore/add-citation-cff` → `main`):**
  - Adds `CITATION.cff` (CFF 1.2.0; authors Nicolas Lazaro, Thiago do Nascimento, Simon Moulds, Frederik Kratzert with verified ORCIDs/affiliations; MIT license for code with data-rights abstract; `version` and `date-released` omitted so Zenodo populates them per release).
  - Adds `.gitattributes` (`planning/ export-ignore`, `.claude/ export-ignore`).
  - `Check Lockfile` is green; maintainer reviewed and approved the contents as-is.
- **Version & build configuration:**
  - `pyproject.toml` (`line 3`, `version = "0.2.1"`) and `uv.lock` are the only package version files requiring updates (`0.2.1` → `0.3.0`).
  - `docs/scripts/metadata_fields.py --check`, `scripts/generate_reference.py --check`, `uv lock --check --default-index https://pypi.org/simple`, and `scripts/check_lockfile_sources.py` all pass on `origin/main`.
  - `main` CI workflows (`Test` locked + fresh PyPI, `Check Documentation`, `Check Lockfile`) are green on `201ce84e`; PR `#1621` (`d9bc8eb7`, `deps: raise pypdf floor to >=7.2.0 and upgrade to 7.4.2`) just merged onto `main` with `Check Lockfile` and `Check Documentation` green (`Test` running at authoring time).
- **Security & dependency floor update (`#1621`):** Raised the `pypdf` runtime floor from `>=6.19.0` to `>=7.2.0` (locked `7.4.2`) to remediate Dependabot alert 98 (`GHSA-vxwm-8m4v-3m2w`). Include this accurately in the `v0.3.0` release notes (e.g., under dependency/upgrade notes). Always fetch fresh `origin/main` before branching for `0.3.0` and reflect any additional commits in `v0.2.1..HEAD` accurately.
- **User-facing changes since `v0.2.1` (`v0.2.1..origin/main`):**
  - **14 new providers** (29 → **43** built-in providers across 28 → **33** countries; new countries: Iceland, Israel, Latvia, Spain, Sweden):
    - `ar_snih` — Argentina, Subsecretaría de Recursos Hídricos (SSRH) SNIH (discharge, stage, water temperature; 778 stations)
    - `de_bayern` — Germany, Bayerisches Landesamt für Umwelt (LfU) GKD Bayern (discharge, stage, water temperature; 593 stations)
    - `de_niwis` — Germany, BfG / LAWA NIWIS (discharge, stage; 395 stations)
    - `de_rlp` — Germany, LfU RLP Wasserportal (discharge, stage; 138 stations)
    - `es_aca` — Spain, Agència Catalana de l'Aigua (ACA), Catalonia (discharge, stage; 91 stations)
    - `es_cedex` — Spain, MITECO & CEDEX Anuario de Aforos (discharge, stage; 1,479 stations)
    - `il_iwa` — Israel, Israel Water Authority, Hydrological Service (discharge, stage; 459 stations, 248 with verified non-null observations in snapshot)
    - `is_imo` — Iceland, Icelandic Meteorological Office (Veðurstofa Íslands, IMO) (discharge, stage, water temperature; 67 stations)
    - `it_bolzano` — Italy, Provincia Autonoma di Bolzano – Alto Adige (South Tyrol) (discharge, stage, water temperature; 55 stations)
    - `it_piemonte` — Italy, Arpa Piemonte (MeteoIdro) (discharge, stage; 144 stations)
    - `it_sir` — Italy, Regione Toscana SIR (discharge, stage; 218 stations)
    - `lv_lvgmc` — Latvia, LVĢMC / data.gov.lv (stage, water temperature; 74 stations)
    - `se_smhi` — Sweden, Swedish Meteorological and Hydrological Institute (SMHI) (discharge, water temperature; 878 stations)
    - `uk_ea` — United Kingdom, Environment Agency (England) Hydrology API (discharge, stage, water temperature; 2,984 stations)
  - **Breaking API change — Station metadata v4 redesign** (`#1436`, `#1472`, `#1474`, and audit waves `#1493`, `#1527`, `#1534`, `#1536`):
    - `rr.metadata(selection, *, extra=False)` replaces the removed `view=` keyword argument and returns a fixed 10-column core schema (`provider_id`, `station_id`, `station_name`, `water_body_name`, `latitude`, `longitude`, `crs`, `drainage_area_km2`, `elevation_m`, `elevation_datum`).
    - New public helpers: `rr.metadata_by_provider(selection, *, extra=True)` and `rr.metadata_fields(target=None)`.
    - `MultiProviderSelectionError` generalized to single-provider operations beyond `fetch()`.
    - Internal packaged catalogue format bumped `CATALOGUE_FORMAT_VERSION = 3 → 4` across all 43 providers (transparent to end users of packaged catalogues).
  - **Breaking dependency floors — Polars 2.x, `pypdf` security floor, & minimum versions** (`#1606`, `#1621`):
    - Requires `polars>=2.1.0` (locked `2.2.0`), `pypdf>=7.2.0` (locked `7.4.2`, addressing `GHSA-vxwm-8m4v-3m2w`), plus explicit lower bounds on `pandas>=3.0.3`, `pydantic>=2.12.5`, `requests>=2.34.2`, and `folium>=0.20.0`.
  - **Reliability & engine fixes:**
    - Chronological canonical observation ordering: observations and observation-grain annotations now sort by `time` and `time_zone` before `facts_id` within each series (`#1613`).
    - Cached failure recovery: retire superseded cached failures across padded windows and broader scopes (`#1614`).
    - `se_smhi` CSV parsing under Polars 2.x (`#1606`).
    - `es_aca` catalogue response origin declaration and placeholder settlement fix (`#1616`), plus catalogue origin certification fixes (`#1619`).
  - **Cache & bundle compatibility:** Observation-store and bundle format versions did **not** change since `v0.2.1` (unlike `0.2.0`, existing local observation caches and format-6 bundles do not require rebuilding).
- **Prior release PR precedents:** `#1196` (`release: prepare version 0.2.0`) and `#1297` (`release: prepare version 0.2.1`) each touched only `pyproject.toml` and `uv.lock`.

## Settled Decisions and Execution Sequence

1. **Step 1 — Merge PR `#1608` before cutting `0.3.0`:**
   - Verify `#1608` is still clean/mergeable with checks green, merge it into `main`, and verify `main` CI (`Test`, `Check Lockfile`) passes on the merged commit.
2. **Step 2a — Prepare and locally verify `release: prepare version 0.3.0`:**
   - Branch from freshly fetched `origin/main` (strictly *after* `#1608` is merged).
   - Bump `version = "0.2.1"` to `version = "0.3.0"` in `pyproject.toml` and refresh `uv.lock` without unrelated dependency churn (e.g., `uv lock --offline` and checking `git diff uv.lock` so only `rivretrieve`'s version line changes, preserving public PyPI URLs `https://pypi.org/simple` and `https://files.pythonhosted.org/`). Keep the diff limited strictly to `pyproject.toml` and `uv.lock`.
   - Run all local release verification gates (listed under *Externally Observable Evidence of Success*).
3. **Step 2b — Open, verify, and merge `release: prepare version 0.3.0`:**
   - Open PR `release: prepare version 0.3.0` against `main` (following `github-writing` conventions, referencing the local verification summary).
   - Confirm `Check Lockfile` passes on the PR, merge it to `main`, and wait for `main` CI (`Test` locked + fresh, `Check Documentation`, `Check Lockfile`) to finish green on the merged `0.3.0` commit before tagging/releasing.
4. **Step 2c — Publish GitHub Release `RivRetrieve 0.3.0` (`v0.3.0`):**
   - Publish a **full** GitHub Release explicitly pinned to the verified `main` commit SHA (e.g., `--target <verified-main-sha>` so no concurrent push slips into the tag):
     - Tag: `v0.3.0`
     - Title: `RivRetrieve 0.3.0`
     - `prerelease`: **false** (unchecked)
     - `draft`: **false**
   - Release notes follow `v0.2.0`'s minor-release structure (verify counts/commits against `v0.2.1..HEAD` on `main` right before publishing):
     - Short opening summary (14 new providers → 43 providers in 33 countries; station metadata v4 redesign; Polars 2.x; reliability fixes).
     - **New providers** Markdown table (provider, country, agency, quantities, stations).
     - **Station metadata redesign** (`rr.metadata(..., extra=False)`, fixed 10-column core schema, `rr.metadata_by_provider(...)`, `rr.metadata_fields(...)`, `MultiProviderSelectionError`).
     - **Reliability & fixes** (chronological canonical ordering, superseded cached-failure retirement, `se_smhi` Polars 2.x CSV parsing, `es_aca` response-origin/placeholder fix, catalogue origin certification, and `pypdf>=7.2.0` security floor update).
     - **Upgrade notes** (breaking removal of `rr.metadata(..., view=...)`, `polars>=2.1.0` / `pypdf>=7.2.0` and updated dependency floors, and explicit note that existing observation caches and format-6 bundles do not require rebuilding).
     - Full changelog compare link (`https://github.com/RivRetrieve/RivRetrieve/compare/v0.2.1...v0.3.0`).
   - Monitor the triggered `.github/workflows/publish-pypi.yml` run until all jobs (`test`, `build`, `publish-pypi`, `deploy-docs`) complete green.

## Scope Boundaries and Explicit Exclusions

- **Clean cut only:** Do not bundle extra feature work, bug fixes, doc edits, or GitHub issue housekeeping (such as refreshing `#870` or touching `#931`) into the `0.3.0` release PR.
- **No TestPyPI dry run:** `main` already runs locked + fresh PyPI CI, and `publish-pypi.yml` re-runs `test.yml` before uploading.
- **Step 3 is out of scope:** Do not edit `CITATION.cff` or `README.md` with Zenodo DOIs/badges in this effort (that requires Frederik to share the minted Concept DOI after Step 2 completes).
- **Do not touch** `tests/typecheck/nominal_window_misuse.py`.

## Constraints and Implementation Discretion

- Follow `AGENTS.md`: use `uv` exclusively; if behind a private mirror pass `--frozen` for routine `uv sync`/`uv run` and ensure `uv.lock` uses only public PyPI URLs (`https://pypi.org/simple` and `https://files.pythonhosted.org/`).
- Follow `github-writing` for the release PR body and GitHub Release notes.
- **Open to the implementing agent:** exact wording, bullet phrasing, and Markdown formatting of the `v0.3.0` release notes and release PR body, and standard merge strategy permitted by the repository.

## Externally Observable Evidence of Success

1. **Step 1 complete:** PR `#1608` is merged into `main`, `CITATION.cff` and `.gitattributes` exist on `origin/main`, and `main` CI is green on the merged commit.
2. **Local verification gates pass on the `release: prepare version 0.3.0` branch (diff strictly `pyproject.toml` + `uv.lock`):**
   - `uv run --frozen ruff format --check`
   - `uv run --frozen ruff check`
   - `uv run --frozen ty check src`
   - `uv run --frozen --extra map pytest --logic-only` (matching `.github/workflows/test.yml` so optional `folium` tests also run locally)
   - `uv run --frozen python scripts/generate_reference.py --check`
   - `uv run --frozen python docs/scripts/metadata_fields.py --check`
   - `uv lock --check --default-index https://pypi.org/simple`
   - `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`
   - `uv build` + isolated wheel import smoke check confirming `rivretrieve.__version__ == "0.3.0"` and `len(rivretrieve.providers()) == 43`
   - `git archive HEAD` inspection confirming `CITATION.cff` is included and `planning/` and `.claude/` are excluded
3. **Step 2b complete:** PR `release: prepare version 0.3.0` passes `Check Lockfile`, is merged into `main`, and all `main` CI workflows (`Test`, `Check Documentation`, `Check Lockfile`) pass on the merged `0.3.0` commit.
4. **Step 2c complete:**
   - GitHub Release `RivRetrieve 0.3.0` (`v0.3.0`) is published as a non-draft, non-prerelease release on the verified `main` commit (after `#1608`).
   - The triggered `.github/workflows/publish-pypi.yml` workflow succeeds across `test`, `build`, `publish-pypi`, and `deploy-docs`.
   - Completion report includes the release URL, workflow run URL, and a brief reminder for Step 3 (Frederik shares **Can manage** on the minted Zenodo record and provides the Concept DOI for the follow-up PR).

## Material Risks and Caveats

- **Irreversible release actions:** Publishing `v0.3.0` permanently uploads `rivretrieve==0.3.0` to PyPI, deploys `RivRetrieve.github.io`, and triggers Zenodo DOI minting. Never publish `v0.3.0` before PR `#1608` is merged and the `0.3.0` commit on `main` is green.
- **Pre-release flag breaks Zenodo trigger:** Marking `v0.3.0` as a pre-release or draft suppresses Zenodo archiving. Verify `prerelease: false` and `draft: false` on publication.
- **Zenodo webhook visibility:** Because the releasing account lacks repo `admin`, Zenodo's webhook delivery cannot be queried via `repos/.../hooks`; if Zenodo does not show the `v0.3.0` record after ~5 minutes, Frederik can inspect the GitHub/Zenodo integration status on Zenodo directly.
