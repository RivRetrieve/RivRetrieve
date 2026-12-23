# Skip CI on `planning/`-only changes

Standalone vision (no associated discussion issue).

Target `main` as the base branch for the implementation PR.

## Desired outcome

Prevent writing, reviewing, and merging planning and vision documents under `planning/` from triggering unnecessary CI runs—specifically the full locked and freshly resolved test suite in `.github/workflows/test.yml` and the lockfile check in `.github/workflows/check-lockfile.yml`—while keeping CI fail-safe for every change outside `planning/` and every mixed commit that touches both `planning/` and another path.

For example, merging PR `#1615` (`8ad4f3d56c43f17a4272847fdd71a20e3100da52`), which only added a markdown file under `planning/visions/`, triggered both `Check Lockfile` (on the PR and on merge to `main`) and the full `Test` workflow (`locked` + `fresh` jobs on merge to `main`).

## Repository facts established during discovery

Verified at `origin/main` (`d5a26b3e`):

- **`.github/workflows/test.yml`** triggers on `push` to `main`, a weekly `schedule`, `workflow_dispatch`, and `workflow_call` (invoked by `.github/workflows/publish-pypi.yml` for release gating). Its `on.push` block currently has no `paths` or `paths-ignore` filter, so every push to `main` runs both the `locked` job (`ruff format --check`, `ruff check`, `ty check src`, `pytest --logic-only`) and the `fresh` job (fresh PyPI venv + `pytest --logic-only`).
- **`.github/workflows/check-lockfile.yml`** triggers on `pull_request`, `push` to `main` and `port/**`, and `workflow_dispatch`, with no `paths` or `paths-ignore` filter. As a result, vision-only PRs and merges also run `Check Lockfile`.
- **`.github/workflows/check-docs.yml`** already uses an explicit `on.push.paths` allowlist (`docs/**`, `web/**`, `src/**`, `scripts/**`, `README.md`, `pyproject.toml`, `mkdocs.yml`, `.github/workflows/check-docs.yml`) and therefore already skips `planning/`-only commits.
- **No required status checks on `main`:** Neither classic branch protection nor GitHub repository rulesets are configured on `main`, so skipping workflows via `paths-ignore` will not leave PRs waiting on a required check.
- **Why `paths-ignore: ["planning/**"]` (not a broader ignore list or an allowlist):**
  - `pytest --logic-only` and `ruff` exercise not only `src/**` and `tests/**`, but also `docs/**`, `scripts/**`, `README.md`, `CONTEXT.md`, `.env.example`, `mkdocs.yml`, `conftest.py`, `pyproject.toml`, `uv.lock`, and `.github/workflows/**`.
  - Using `paths-ignore: ["planning/**"]` is fail-safe: newly added top-level files and mixed commits touching `planning/` plus any other path automatically continue triggering CI.
- **Existing workflow tests and documentation:**
  - `tests/test_ci_workflow.py` asserts `.github/workflows/test.yml`'s trigger keys and `push.branches`, and does not currently assert `paths-ignore`.
  - `tests/test_lockfile_workflow.py` (`test_lockfile_workflow_covers_all_prs_and_port_branches`) currently asserts `on_config["pull_request"] in (None, "", {})` and checks `push.branches` and `workflow_dispatch`.
  - `docs/development-conventions.md` describes when `.github/workflows/test.yml` and `.github/workflows/check-lockfile.yml` run.

## Settled decisions and requirements

1. **Filter `.github/workflows/test.yml` on `push`:**
   - Add `paths-ignore: ["planning/**"]` under `on.push`.
   - Preserve `on.push.branches: [main]`, the absence of `on.pull_request`, `on.schedule`, `on.workflow_dispatch`, `on.workflow_call`, permissions, and all job/step definitions unchanged.
   - Do not combine `paths` and `paths-ignore` on the same event trigger (disallowed by GitHub Actions).
2. **Filter `.github/workflows/check-lockfile.yml` on `pull_request` and `push`:**
   - Add `paths-ignore: ["planning/**"]` under `on.pull_request` and under `on.push`.
   - Keep `on.pull_request` unrestricted by target branch or activity type (i.e., containing only `paths-ignore: ["planning/**"]`, with no `branches`, `branches-ignore`, `types`, or `paths` keys) so all non-`planning/` PRs remain covered.
   - Preserve `on.push.branches` (`main` and `port/**`), `on.workflow_dispatch`, permissions, and all job/step definitions unchanged.
   - Do not combine `paths` and `paths-ignore` on the same event trigger.
3. **Update workflow contract tests:**
   - In `tests/test_ci_workflow.py`, assert that `test.yml`'s `on.push` defines `paths-ignore: ["planning/**"]` and does not define `paths`.
   - In `tests/test_lockfile_workflow.py`, update `test_lockfile_workflow_covers_all_prs_and_port_branches` to assert that `on.pull_request` equals `{"paths-ignore": ["planning/**"]}` (preserving the all-PRs guarantee without `branches`, `branches-ignore`, `types`, or `paths`) and that `on.push` defines `paths-ignore: ["planning/**"]` without `paths`, while continuing to verify `main` and `port/**` branch coverage and `workflow_dispatch`.
4. **Update contributor documentation:**
   - In `docs/development-conventions.md`, note that changes limited to `planning/**` do not trigger `.github/workflows/test.yml` or `.github/workflows/check-lockfile.yml`.

## Scope boundaries and explicit exclusions

- **Do not change `.github/workflows/check-docs.yml` or `.github/workflows/publish-pypi.yml`.** `check-docs.yml` already excludes `planning/**`, and `publish-pypi.yml` calls `test.yml` via `workflow_call` (which is unaffected by `push.paths-ignore`).
- **Do not broaden `paths-ignore` beyond `planning/**`.** Keep all other paths covered by default.
- **Do not change `test.yml` or `check-lockfile.yml` job commands, Python version, caching, or branch lists**, and do not re-add `pull_request` to `test.yml`.
- **Do not modify `scripts/check_lockfile_sources.py` or `pyproject.toml`.**

## Externally observable evidence of success

- `uv run --frozen pytest --logic-only` (including `tests/test_ci_workflow.py`, `tests/test_lockfile_workflow.py`, and `tests/test_documentation.py`), `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, and `uv run --frozen ty check src` all pass.
- Both `.github/workflows/test.yml` and `.github/workflows/check-lockfile.yml` parse cleanly as valid GitHub Actions workflows using `paths-ignore: ["planning/**"]` without conflicting `paths` keys.
- Once merged to `main`, a subsequent PR and merge modifying only files under `planning/` triggers zero GitHub Actions workflows (`Test`, `Check Lockfile`, and `Check Documentation` all stay skipped), while changes touching any path outside `planning/`—including mixed commits—continue triggering CI normally, and `test.yml` remains callable by `publish-pypi.yml`, `schedule`, and `workflow_dispatch`.

## Material risks and trade-offs

- **Historical vision references in five provider doc tests:** Five existing tests (`tests/test_be_wal_documentation.py`, `tests/test_co_ideam_documentation.py`, `tests/test_de_rlp_documentation.py`, `tests/test_ee_est_documentation.py`, and `tests/test_ie_opw_documentation.py`) read specific historical vision files under `planning/visions/`. An isolated edit to one of those five historical files would not trigger `test.yml` on push to `main`; any drift would still be caught by the next non-`planning/` push, the weekly scheduled `Test` run, or the release gate.
- **Future required status checks:** If GitHub branch protection or a ruleset is later enabled requiring `Check Lockfile` or `Test` as a required PR check on `main`, `paths-ignore` on `pull_request` would leave `planning/`-only PRs stuck in `Expected — Waiting for status to be reported` unless the check configuration is adjusted (for example, via a path-filtered job inside the workflow instead of a workflow-level trigger filter).

## Open to implementation

- Exact assertion layout and naming in `tests/test_ci_workflow.py` and `tests/test_lockfile_workflow.py` (including whether to keep or refine the existing test function name in `tests/test_lockfile_workflow.py`).
- Exact wording of the trigger-exclusion note in `docs/development-conventions.md`, consistent with `docs/AGENTS.md`.
