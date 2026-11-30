# Update README code snippets for source annotations

Associated issue: https://github.com/RivRetrieve/RivRetrieve/issues/961

Implementation of this vision completes [#961](https://github.com/RivRetrieve/RivRetrieve/issues/961). Publishing this vision does not complete the issue.

## Outcome

Update the code snippets and brief accompanying pointers in root `README.md` (which also generates the documentation homepage `docs/index.md`) so both human newcomers and coding agents see how to discover and project source annotations on a fetched `ObservationResult`.

Root `README.md` already states under *What RivRetrieve does and does not do* that published quality flags are preserved as optional, uninterpreted source annotations, and `docs/usage.md#source-annotations` already documents the full annotation workflow. However, neither the Quick start example nor the coding-agent onboarding prompt in `README.md` shows `rr.annotations(result)` or `annotations=True`, leaving first-time readers and coding agents unaware of how to access annotations from the entry-point documentation.

## Settled decisions

1. **Snippets to update:** Update both of the `README.md` snippets that inspect a fetched `result`:
   - **Quick start (`## Quick start`):** Extend the existing USGS `07374000` (`2023-01-01`) example **inline** (do not add a separate Quick start subsection) using the existing compact `.select(...).rows()` print style to demonstrate both:
     - **Discovery:** `rr.annotations(result)` (listing `usgs_nwis.daily` fields `approval_status` and `qualifier`).
     - **Observation-grain projection:** `result.to_polars(annotations=True)` (showing `approval_status='Approved'`, `qualifier=None`).
   - **Coding-agent onboarding prompt (`## Use with a coding agent`):** This vision supersedes the verbatim prompt text from `planning/visions/2026-10-04-agent-onboarding-prompt.md` for the updates below. Update the inspection lines in the prompt so coding agents see `rr.annotations(result)` and `result.to_polars(annotations=True)` alongside `result.data`, `result.issues`, and `rr.series(result)`:
     ```text
     # Inspect observations, retrieval issues, source-series outcomes, and source annotations.
     result.data
     result.issues
     rr.series(result)
     rr.annotations(result)
     result.to_polars(annotations=True)
     ```
     Preserve the prompt's concise, progressive-disclosure style. Because the prompt is being revised on `main`, also ensure its `rr.find(...)` call agrees with the current public API (`frequency="P1D"`, not legacy `"daily"` which raises `ValueError` on `main`). Optionally add a brief clause noting that published flags are preserved as optional, uninterpreted source annotations.

2. **Accompanying prose and links in `README.md`:**
   - In the short paragraph below the Quick start block, note that `result.data` keeps harmonised observations while source-published annotations can be discovered with `rr.annotations(result)` and projected with `annotations=True`, linking to `https://rivretrieve.github.io/usage/#source-annotations`.
   - Mention source annotations in the `Usage` bullet under `## Documentation`.

3. **Keep deeper annotation options in `docs/usage.md`:**
   - Leave `to_pandas(annotations=...)`, specific field selection, series-grain annotations (`rr.series(result, annotations=...)`), and direct schema table reads (`rr.annotations(result, schema=...)`) to `docs/usage.md#source-annotations`.

## Scope boundaries and exclusions

- **In scope:** Root `README.md` and affected documentation/contract tests.
- **Out of scope:**
  - The offline Brazil `br_ana` variant snippet (`### When an agency publishes different versions for the same variable`), which performs `find`/`pick` without `fetch`.
  - Provider documentation pages in `docs/providers/` (all providers declaring annotations in code already document them) and `docs/usage.md` (already has a verified `### Source annotations` section).
  - Library API, provider behavior, fixtures, recordings, or packaging changes.
  - Historical vision files (in particular, do not rewrite `planning/visions/2026-10-04-agent-onboarding-prompt.md` merely to satisfy a test).

## Repository facts and constraints

- **Recorded Quick start fixture:** `tests/test_documentation_examples.py` executes every Python code block in `README.md` against retained recordings and checks every `print(...)` against its `# Output:` comment (`test_documentation_output_contracts`, `test_newcomer_page_examples_execute`). The recorded USGS `07374000` (`2023-01-01`) response already carries `usgs_nwis.daily` annotations (`approval_status='Approved'`, `qualifier=None`), matching `docs/usage.md#source-annotations`.
- **Absolute links for PyPI:** `tests/test_documentation.py::test_readme_links_work_outside_the_repository` requires cross-page links in root `README.md` to be absolute `https://` URLs (same-page `#` anchors and `mailto:` are also permitted; link to `https://rivretrieve.github.io/usage/#source-annotations`).
- **Agent-prompt contract test:** `tests/test_reference_contracts.py::test_homepage_preserves_approved_agent_prompt` currently reads the expected prompt text directly from `planning/visions/2026-10-04-agent-onboarding-prompt.md` and asserts exact equality with both `README.md` and the rendered homepage `<details id="agent-prompt">`. Updating the prompt in `README.md` requires updating that test contract cleanly so it validates the updated prompt and homepage copy behavior without mutating the historical vision.
- **Homepage generation:** `docs/hooks.py:on_pre_build` syncs root `README.md` into `docs/index.md` during MkDocs builds. Edit `README.md`, not a generated `docs/index.md`.
- **Legacy frequency value in current agent prompt:** On `main`, `README.md`'s coding-agent prompt still shows `frequency="daily"`, while `README.md` Quick start and `docs/usage.md` use ISO 8601 `frequency="P1D"` (and `docs/usage.md` notes legacy `"daily"` raises `ValueError`). Updating the prompt should keep its example valid against the current public API.

## Open to implementation

- Exact phrasing of the 1–2 follow-up prose sentences below Quick start and any brief annotation clause in the coding-agent prompt.
- How `test_homepage_preserves_approved_agent_prompt` verifies the updated prompt (for example, via a test constant or targeted content assertions alongside exact `README.md` ↔ rendered `index.html` parity) without mutating `planning/visions/2026-10-04-agent-onboarding-prompt.md`.

## Evidence of completion

- Root `README.md` shows `rr.annotations(result)` and `result.to_polars(annotations=True)` inline in the Quick start with verified `# Output:` comments, links to `https://rivretrieve.github.io/usage/#source-annotations`, and includes `rr.annotations(result)` and `result.to_polars(annotations=True)` (with valid `frequency="P1D"`) in the coding-agent prompt.
- Affected documentation and contract tests pass via `uv run pytest`, including `tests/test_documentation.py`, `tests/test_documentation_examples.py` (with recorded/retained evidence where required by the suite), and `tests/test_reference_contracts.py` (which also exercises strict MkDocs rendering with synthetic site assets when local frontend/map build outputs are absent).
- If local site assets are present, `uv run mkdocs build --strict` also succeeds and the generated homepage preserves both the updated Quick start and the copyable coding-agent prompt.
