# Polars 2.x migration, `se_smhi` CSV fix, and fresh-dependency CI

Migrate RivRetrieve cleanly onto Polars 2.x, resolve the `se_smhi` CSV parsing failure reported in [Issue #1600](https://github.com/RivRetrieve/RivRetrieve/issues/1600), decouple catalogue and provenance equivalence tests from Polars writer-version Parquet footer bytes, and add GitHub Actions test verification against both the locked environment and freshly resolved PyPI dependencies. Completing the implementation described in this vision completes `#1600`; publishing this vision alone does not.

Target `main` as the base branch for implementation PRs.

## Why this matters

Fresh installations of RivRetrieve outside `uv.lock` resolve `"polars"` from `pyproject.toml` to Polars 2.x (`polars==2.1.0`), where every `se_smhi` observation fetch fails with `source.unsupported_structure` (`Malformed SMHI CSV body... provided new_columns does not match number of columns in file (3 != 6 in file)`).

The defect escaped RivRetrieve's existing verification pipeline not because of missing test fixtures—both `tests/test_se_smhi_retrieval.py` and `tests/test_se_smhi_verification_recorded.py` already exercise 5–6-column SMHI CSVs—but because of a four-link dependency-environment blind spot:

1. `pyproject.toml` declared `"polars"` with no version bounds, while `uv.lock` remained pinned to `polars==1.40.1` (locked in May 2026, prior to Polars 2.0/2.1 in October 2026).
2. Every verification layer—local `--logic-only` runs, controlled `verification-evidence` `verify.py` runs (`uv run --isolated --frozen`), Step 6/8 live probes, and offline installed-wheel tests (`tests/_distribution.py`, which runs `uv pip install --offline --no-deps` and links host `site-packages` via `dependencies.pth`)—executed exclusively against locked `polars==1.40.1`.
3. `.github/workflows/` had only `check-lockfile.yml`, `check-docs.yml`, and `publish-pypi.yml`, with no CI workflow running `pytest` against either locked or freshly resolved PyPI dependencies.
4. Polars 1.40.1 emitted no `DeprecationWarning` (verified with `python -W always`) for `columns=[0, 1, 2]` combined with 3-element `new_columns` on a 6-column CSV.

## Established repository facts

Baseline measured at `main` (`17403edaadfc137f5fd6873118be2a0c076e01d1`) by running `pytest --logic-only` in an isolated Polars 2.1.0 environment (**6,111 passed, 12 failed**):

- **`se_smhi` CSV parsing (9 failures):** `src/rivretrieve/_internal/providers/se_smhi/parse.py` (`_read_observation_columns`, lines 199–210) calls `pl.read_csv(..., separator=";", has_header=False, columns=[0, 1, 2], new_columns=["time_raw", "value_raw", "quality"], ..., truncate_ragged_lines=True)` on SMHI CSV bodies that carry 3 observation columns plus trailing Swedish metadata/legend columns (up to 6 semicolon-separated columns). Under Polars 2.x, `new_columns` length is strictly validated against the total column count in the file even when `columns=[0, 1, 2]` selects a subset, raising `SchemaError` (a `PolarsError`), which `parse.py` wraps as `UnsupportedSourceStructureError`. All 9 failing tests are in `tests/test_se_smhi_public.py` and `tests/test_se_smhi_retrieval.py`.
- **Other `pl.read_csv` call sites (0 failures):** The remaining `pl.read_csv` sites in `src/rivretrieve/`—`ie_opw/parse.py` (exact 3-column CSV, `truncate_ragged_lines=False`), `it_sir/parse.py` (pre-validates `line.count(b";") == 2`, `truncate_ragged_lines=False`), and `co_ideam/parse.py` (`has_header=True`, no `new_columns`, pre-validates 3 columns)—all pass under Polars 2.1.0.
- **Parquet writer metadata & provenance tests (3 failures + catalogue origin certification impact):**
  - Runtime reading of all 42 committed packaged catalogues works cleanly on Polars 2.1.0.
  - However, Polars 2.x embeds its exact version and git build hash in every written Parquet file's `created_by` metadata (e.g., `Polars (python) version 2.1.0 (build 7f902bd3...)` vs. `Polars` in 1.40.1), changing the raw Parquet file bytes and byte length even when schema and row contents are identical.
  - Three `--logic-only` tests fail under Polars 2.1.0 because they re-encode committed `CatalogueEvidence` tables in memory and compare the resulting `provenance.json` SHA-256 or `EvidenceHeader.files` against Polars-1.40.1-built disk artifacts:
    - `tests/test_internal_registry.py::test_observation_result_carries_shared_acquisition_provenance`
    - `tests/test_pl_imgw_acquisition_provenance.py::test_packaged_poland_provenance_propagates_with_source_series_context`
    - `tests/test_catalogue_evidence_memory.py::test_national_normalization_releases_row_buffers_before_closure`
  - Likewise, `tests/test_catalogue_origin_certification.py` (lines 2338–2359 and 2396–2398) and `tests/_catalogue.py` (`catalogue_content_without_build_identity`, lines 39–54) compare rebuilt vs. committed `.parquet` files by raw bytes (`assert rebuilt == committed`) and leave `.parquet` `sha256`/`contentSize` fields intact when comparing `croissant.json`. Rebuilding all 42 catalogues under Polars 2.1.0 would still break again on the very next Polars patch or minor release (`2.1.1`, `2.2.0`) due to the build-stamped `created_by` footer.
- **Repository visibility and CI cost:** `RivRetrieve/RivRetrieve` is a public GitHub repository, so standard `ubuntu-latest` GitHub Actions runners are free (`$0`).

## Settled decisions and scope

### 1. Polars 2.x requirement and `pyproject.toml` dependency bounds

- **No dual Polars 1.x/2.x support.** Require `polars>=2.1.0` in `pyproject.toml` and upgrade `uv.lock` to `polars==2.1.0` (ensuring `uv.lock` remains on public PyPI URLs and passes `scripts/check_lockfile_sources.py` and `uv lock --check`).
- Follow modern `uv` / PyPA library best practices: **lower bounds only, no speculative upper bounds**. Add lower bounds to the remaining currently bare runtime dependencies (`pandas`, `pydantic`, `requests`) and the bare optional dependency (`folium` under `[project.optional-dependencies].map`) matching the currently locked tested versions in `uv.lock` (`pandas>=3.0.3`, `pydantic>=2.12.5`, `requests>=2.34.2`, `folium>=0.20.0`), consistent with the rest of `pyproject.toml`. Leave `urllib3>=2.8.0,<3` unchanged.

### 2. Fix `se_smhi` CSV parsing under Polars 2.x

- Update `src/rivretrieve/_internal/providers/se_smhi/parse.py` (`_read_observation_columns`) so reading the first 3 semicolon-delimited columns succeeds on 3- to 6+-column SMHI CSVs under Polars 2.x.
- Preserve all existing source-fidelity and failure-isolation invariants:
  - SMHI legend/note-only rows (`;;;...`) continue to be dropped cleanly.
  - Truncated rows with fewer than 3 columns and malformed CSV bodies continue to raise `UnsupportedSourceStructureError`.
- Keep existing `se_smhi` 6-column unit tests passing and ensure explicit regression coverage protects the 6-column SMHI CSV shape under Polars 2.x.
- Re-verify all other `pl.read_csv` call sites in `src/rivretrieve/` remain safe under Polars 2.x.

### 3. Decouple Parquet rebuild/equivalence checks from Polars writer container bytes

- **Do not rebuild the 42 existing packaged catalogues.** All committed catalogues remain valid and readable as-is under Polars 2.x.
- **Preserve on-disk artifact integrity checks:** Runtime loading and integrity checks must continue verifying `format.json`, `provenance.json`, and `croissant.json` SHA-256 digests against the actual files on disk within each catalogue build.
- **Fix the 3 `--logic-only` provenance tests** (`tests/test_internal_registry.py`, `tests/test_pl_imgw_acquisition_provenance.py`, `tests/test_catalogue_evidence_memory.py`) so they verify the real contract—on-disk provenance SHA-256 propagation, logical `EvidenceHeader` claims, and exact `assert_frame_equal` equality of the 5 evidence relation frames—without assuming that re-encoding a Parquet file under a newer Polars version reproduces Polars 1.40.1's raw Parquet bytes.
- **Fix catalogue rebuild equivalence checks** in `tests/test_catalogue_origin_certification.py` and `tests/_catalogue.py` (`catalogue_content_without_build_identity`):
  - Compare rebuilt vs. committed `.parquet` files by exact schema, column order, row order, and values (`assert_frame_equal`) rather than raw container bytes, while keeping existing JSON/byte comparison for non-Parquet files.
  - Ensure `croissant.json` equivalence comparison ignores Polars-writer-dependent `.parquet` `sha256`/`contentSize` differences across rebuilds while still validating that `croissant.json` structure, distribution membership, non-Parquet digests (such as `provider.json`), and Parquet structural metadata (`@id`, `contentUrl`, `encodingFormat`) match—and that the rebuilt catalogue's own `croissant.json` digests remain internally valid against its own rebuilt files.
  - Update the existing contract test `tests/test_catalogue_lazy_pushdown.py::test_catalogue_content_without_build_identity_strips_format_and_provenance_digests` (and keep `tests/test_catalogue_descriptor.py::test_build_identity_comparison_preserves_source_content` green) to reflect this updated boundary: non-Parquet distribution digests and Parquet structural metadata remain sensitive, while `.parquet` `sha256`/`contentSize` differences are ignored across rebuilds.

### 4. Add GitHub Actions test CI (locked + freshly resolved) and release gate

- Add a GitHub Actions workflow on `ubuntu-latest` covering two distinct environments:
  1. **Locked (`uv.lock`):** `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`, and `uv run --frozen pytest --logic-only -n auto --dist worksteal`.
  2. **Freshly resolved (unlocked):** Create a clean environment resolving RivRetrieve's runtime dependencies, optional `map` extra (if installed in the test environment), and the `dev` dependency group (`uv-build`, `mlcroissant`, `mkdocs`, `pytest`, `pytest-xdist`, etc.) directly from `pyproject.toml` against current public PyPI **without reading or mutating `uv.lock`** (for example, a fresh `uv venv` + `uv pip install -e ".[map]" --group dev`), then run `pytest --logic-only -n auto --dist worksteal`—exercising the exact dependency resolution a fresh PyPI user receives while supplying the `dev` packages required by `--logic-only` tests.
- **Trigger cadence (low-noise):**
  - Pushes to `main`
  - Pull requests targeting `main` (do **not** trigger on PRs targeting `port/**` WIP branches)
  - Weekly scheduled cron (to detect upstream PyPI dependency breaks proactively between releases)
  - Manual `workflow_dispatch` (so maintainers can verify before tagging a release)
- **Pre-publish release gate:** Gate `publish-pypi` and `publish-testpypi` in `.github/workflows/publish-pypi.yml` on the CI test workflow passing (both the locked job—including `ruff`, `ty`, and `pytest --logic-only`—and the freshly resolved `--logic-only` job, e.g. via `workflow_call`), so a broken fresh PyPI resolution cannot be uploaded to PyPI.
- Update `docs/development-conventions.md` to accurately describe the new CI workflow and release gating.

## Explicit exclusions

- No Polars 1.x backward-compatibility shims or dual-version test matrix.
- No rebuilding or modifying any of the 42 packaged provider catalogues in `src/rivretrieve/_internal/providers/*/catalogue/`.
- No speculative upper bounds (`<3`, `<4`, etc.) added to `pyproject.toml`.
- No weakening of on-disk catalogue digest validation (`croissant.json`, `format.json`, `provenance.json`) or `se_smhi` malformed/truncated CSV detection.
- No changes to the private `verification-evidence` repository inside this PR (though archive-backed verification behavior is noted under risks below).

## Externally observable evidence of success

1. `uv.lock` pins `polars==2.1.0` (or current 2.x), uses public PyPI URLs only, and passes `uv lock --check --default-index https://pypi.org/simple` and `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`.
2. In the locked environment (`uv run --frozen`):
   - `pytest --logic-only -n auto --dist worksteal` passes with 0 failures (including all `se_smhi` tests and the 3 previously failing provenance tests).
   - `ruff format --check`, `ruff check`, and `ty check src` pass cleanly.
3. In a freshly resolved unlocked environment resolving runtime + `dev` dependencies from `pyproject.toml` against public PyPI without reading or mutating `uv.lock`:
   - `pytest --logic-only -n auto --dist worksteal` passes with 0 failures under current PyPI Polars 2.x.
   - `se_smhi` parsing succeeds on 6-column SMHI CSVs and still raises `UnsupportedSourceStructureError` on malformed/truncated rows.
4. Unit tests for `catalogue_content_without_build_identity` (including `tests/test_catalogue_lazy_pushdown.py::test_catalogue_content_without_build_identity_strips_format_and_provenance_digests` and `tests/test_catalogue_descriptor.py::test_build_identity_comparison_preserves_source_content`) and catalogue certification helpers verify that Parquet schema/value regressions, non-Parquet digest changes, and Parquet structural metadata changes are still caught while writer-footer-only `.parquet` byte differences are tolerated.
5. GitHub Actions workflow files validate cleanly, run both locked and freshly resolved checks on the agreed triggers, and gate PyPI publishing in `.github/workflows/publish-pypi.yml`.

## Risks and verification notes

- **Archive-backed verification (`verification-evidence`):** Running `tests/test_se_smhi_verification_recorded.py` and the full retained-input `tests/test_catalogue_origin_certification.py` rebuild requires the private `RivRetrieve/verification-evidence` coordinator (`verify.py`), which cannot run in public CI. After implementation merges (or on the PR branch), run `verify.py` against `tests/test_se_smhi_verification_recorded.py` and `tests/test_catalogue_origin_certification.py` to confirm Polars 2.1.0 passes end-to-end against genuine retained recordings and rebuilds. Report those archive-backed checks separately if archive access is unavailable during implementation.
- **GitHub Release vs. PyPI gate timing:** `.github/workflows/publish-pypi.yml` triggers on `release: [published]`, meaning the GitHub tag and Release exist before `publish-pypi.yml` runs. The release gate prevents publishing a broken package to PyPI, while the `main` push check, weekly cron, and `workflow_dispatch` allow catching issues *before* creating a GitHub Release.
- **Offline distribution test fixture (`tests/_distribution.py`):** The existing offline wheel/sdist tests continue to verify offline installation and excluded private files using host `site-packages`; fresh PyPI resolution is intentionally verified by the new unlocked CI job rather than adding network access to `--logic-only` offline distribution tests.
- **`MemoryCatalogueStore` provenance re-encoding note:** Built-in providers use `DiskCatalogueStore`, which reads on-disk `provenance.json` and Parquet files directly and is unaffected by Polars writer changes. By contrast, `MemoryCatalogueStore.provenance_sha256()` hashes the loaded `EvidenceHeader` JSON while `MemoryCatalogueStore.packaged_provenance_files()` re-encodes via `encode_catalogue_evidence(...)` under the active Polars version—which is why `test_observation_result_carries_shared_acquisition_provenance` failed when wrapping a Polars-1.40.1-loaded artifact in `MemoryCatalogueStore`. Note this boundary if `MemoryCatalogueStore` is ever exported via `export_bundle(..., include_provenance=True)` from an artifact built under an older Polars version.

## Open to implementation

- Exact `se_smhi/parse.py` CSV read form (e.g., passing `extra_columns="ignore"` vs. reading `columns=[0, 1, 2]` without `new_columns` and renaming afterward).
- Exact GitHub Actions workflow filename, reusable-workflow factoring with `publish-pypi.yml`, and `uv` caching configuration.
- Exact test helper factoring for Parquet frame comparisons and `croissant.json` normalization in `tests/_catalogue.py` and `tests/test_catalogue_origin_certification.py`.
