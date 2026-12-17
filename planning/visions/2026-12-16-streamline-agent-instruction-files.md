# Streamline Agent Instruction Files

## Outcome

Aggressively streamline RivRetrieve's repository-level agent instruction files (`AGENTS.md`, `docs/AGENTS.md`, and `CLAUDE.md`) to align with current frontier-model context-engineering standards:

- Cut root `AGENTS.md` from 94 lines down to roughly 30 lines of strictly non-discoverable commands, environment landmines, hard domain and safety boundaries, and progressive-disclosure pointers.
- Tighten `docs/AGENTS.md` from 150 lines down to roughly 55 to 65 lines so it removes generic composition filler while retaining strong anti-AI-prose guardrails, RivRetrieve's hydrology-reader framing, a few compact before/after examples, and a concise public API docstring rule relocated from root `AGENTS.md`.
- Delete the 1-line `CLAUDE.md` shim so root `AGENTS.md` is the single universal instruction file.
- Update affected internal documentation links so link and anchor checks continue to pass.

This matters because empirical evaluations of repository context files (including the 2026 ETH Zurich / LogicStar.ai study) show that bloated or overly generic instruction files dilute model attention, increase token and step overhead by roughly 20%, and can reduce task success on frontier coding models. Every line in root `AGENTS.md` is loaded on every turn; only non-discoverable operational facts, hard negative or domain invariants that generic engineering instinct would violate, and signposts to task-specific guides earn that cost. Documentation style rules remain valuable because agents default to poor prose styles out of the box, but those rules belong solely in `docs/AGENTS.md` where they are loaded only for documentation and docstring work.

## Settled decisions

### 1. Root `AGENTS.md` (~30 lines)

Keep only four tight elements:

1. **Purpose (one sentence) and architecture pointer:** State RivRetrieve's core promise (faithful, traceable access to river-gauge data from national hydrology agencies through one consistent shape, harmonising objective identity and physics while leaving source judgement uninterpreted) and link to `docs/architecture.md`.
2. **Commands and environment landmines:**
   - Use `uv` exclusively (`uv sync`, `uv run`, `uv add`, `uv add --dev`).
   - Pass `--frozen` when behind an internal or private package mirror and keep `uv.lock` on public PyPI URLs (`https://pypi.org/simple` and `https://files.pythonhosted.org/`).
   - Exact verification commands: `uv run pytest --logic-only`, `uv run ruff format`, `uv run ruff check --fix`, and `uv run ty check src`.
   - Note that `tests/typecheck/nominal_window_misuse.py` is an intentional negative fixture exercised by engine-contract tests; do not suppress or "fix" it.
3. **Hard domain and safety boundaries (concise bullets):**
   - **Source fidelity:** Preserve source facts, vocabulary, and unknowns. Never infer source judgement, time zones, temporal support, or defaults, and never invent unpublished hydrological products. Keep null values, absent rows, and failed requests distinct.
   - **Failure isolation:** Raise on fatal internal contract errors; retain supported source failures as partial-result issues with identity and reason rather than silently swallowing them or replacing the partial-result model with a blanket crash.
   - **Verification evidence and security:** Never weaken mandatory checks or substitute derived data for original evidence; report unavailable mandatory evidence as blocked. Keep controlled source material and credentials out of public repositories, logs, caches, artifacts, and distribution packages.
4. **Progressive-disclosure pointers (one line each):**
   - Provider ports: `docs/maintenance/provider-ports.md`
   - Verification evidence and private archive (`https://github.com/RivRetrieve/verification-evidence`): `docs/maintenance/evidence.md`
   - Testing strategy: `docs/maintenance/testing.md`
   - Documentation in `docs/` and public API docstrings: `docs/AGENTS.md`

Delete outright from root `AGENTS.md` (do not archive deleted generic advice in another doc):

- `Library boundaries and types` (generic software-design instincts already applied by frontier models, plus architectural boundaries already owned by `docs/architecture.md`).
- `Tests` prose and code snippet (already owned by `docs/maintenance/testing.md`, and the snippet includes `xr.testing.assert_identical` even though `xarray` is not a dependency in `pyproject.toml`).
- The 17-line `Public API docstrings` section (relocated in compact form to `docs/AGENTS.md`).

### 2. Documentation and docstring guide (`docs/AGENTS.md`, ~55 to 65 lines)

Trim repetition and generic textbook writing advice across the existing 7 sections while deliberately keeping strong anti-AI-prose guardrails and RivRetrieve-specific framing:

- **Scope:** Apply to documentation in `docs/` and public API docstrings.
- **Audience:** Write for an educated hydrology reader with basic Python knowledge; do not assume software-engineering expertise or knowledge of RivRetrieve internals.
- **Anti-AI-prose rules (keep explicit and concrete):**
  - Forbid em dashes (use a sentence break, comma, parentheses, or connecting word).
  - Forbid rhetorical contrastive negation (`not merely X, but Y`); keep factual negatives only for real limitations or likely misunderstandings.
  - Forbid promotional language, inflated claims, forced friendliness, section-announcing filler, and decorative transitions.
  - Use consistent terms rather than rotating technical synonyms, and unpack dense noun clusters.
- **Practical, source-faithful substance:**
  - Describe current behavior and practical user consequences rather than internal verification methods, receipt internals, or catalogue-counting procedures (leave evidence-gathering methods in maintainer records).
  - Preserve units, qualifications, unknowns, and the distinction between null values, absent rows, and failed requests.
  - Give readable code examples with accurate output in comments and blank lines between logical steps.
- **Before and after examples:** Retain 2 to 3 compact before/after examples illustrating the shift from internal provenance or unit-code jargon to practical user prose.
- **Relocated `Public API docstrings` section (~3 to 4 lines):**
  - Use NumPy-style docstrings (rendered by `mkdocstrings`) for public functions and user-facing returned types, methods, and attributes, including those implemented under `_internal`.
  - Omit redundant prose or sections when the name and signature already explain the interface; document non-obvious constraints, units, return contents, side effects, and failure behavior.
  - Follow the same prose rules above and keep docstrings accurate when interfaces change.

### 3. Delete `CLAUDE.md`

Remove the root `CLAUDE.md` file (currently a 1-line stub: `See [AGENTS.md](./AGENTS.md).`). Modern Claude Code loads `AGENTS.md` natively when `CLAUDE.md` is absent; leaving a 1-line stub causes Claude Code to read the stub instead of falling back directly to `AGENTS.md`, adding an unnecessary indirection step.

### 4. Update affected internal links

Update `docs/development-conventions.md` (currently line 38 links to `../AGENTS.md#public-api-docstrings`) so it points to the relocated section in `docs/AGENTS.md` via the GitHub URL (`https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/AGENTS.md#<anchor>` matching the exact heading slug written in `docs/AGENTS.md`, or by combining lines 37 and 38 into a single GitHub URL to `docs/AGENTS.md`). Do not use a relative `(AGENTS.md#...)` link: `mkdocs.yml` excludes `docs/AGENTS.md` from site output and `docs/hooks.py` only rewrites links outside `docs/`, so a relative link breaks the built documentation site. If a `#<anchor>` fragment is used on the GitHub URL, verify manually that it matches the chosen heading slug in `docs/AGENTS.md` because neither `tests/test_documentation.py` nor `mkdocs build --strict` checks external URL fragments.

## Repository facts verified on `main`

- Root `AGENTS.md` is 94 lines (previously reduced from 61 KB in `planning/visions/2026-09-02-streamline-agents-md.md`, then incrementally expanded).
- `docs/AGENTS.md` is 150 lines (with 3 before/after examples plus a 4th prose subsection on provider introductions); `CLAUDE.md` is 1 line.
- `mkdocs.yml` line 12 excludes `AGENTS.md` from `docs/` via `exclude_docs: AGENTS.md`, and `docs/hooks.py` (`on_page_markdown`) rewrites relative links targeting files outside `docs/` (or under `docs/provider_ports/`) to GitHub URLs, not links inside `docs/`. That is why `docs/development-conventions.md` line 37 already links to `docs/AGENTS.md` using a GitHub URL (`https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/AGENTS.md`).
- `docs/maintenance/provider-ports.md` line 538 links to `../AGENTS.md` (resolving to `docs/AGENTS.md`). That link must remain valid.
- `tests/test_documentation.py` (`test_documentation_local_links_and_python_syntax`, lines 70 to 89) checks every local Markdown link and `#heading` fragment anchor across listed documentation pages (including `docs/development-conventions.md`), while skipping `https://` URLs.
- `tests/test_reference_contracts.py` runs an offline `mkdocs build --strict` against stubbed documentation assets and renders `development-conventions/index.html`, catching broken site links.
- `tests/test_uk_nrfa_documentation.py` line 218 explicitly asserts `"\u2014" not in page, "docs/AGENTS.md forbids em dashes in docs/providers/uk_nrfa.md"`.
- `pyproject.toml` does not list `xarray` in either runtime or dev dependencies, confirming the `xr.testing.assert_identical` snippet in `AGENTS.md` is stale.
- No workflow under `.github/workflows/` references `AGENTS.md` or `CLAUDE.md`.

## Scope boundaries and exclusions

- **In scope:** Root `AGENTS.md`, `docs/AGENTS.md`, deletion of `CLAUDE.md`, and link updates in `docs/development-conventions.md` (and any other active doc reference found to break).
- **Out of scope:** Any changes to Python source code, tests, catalogues, provider behavior, CI workflows, `mkdocs.yml`, `docs/hooks.py`, or other documentation content outside fixing broken references. Do not reopen architecture, testing, or evidence policies owned by `docs/architecture.md` and `docs/maintenance/*.md`.

## Implementation discretion

- Exact wording, heading titles, and bullet grouping in root `AGENTS.md` and `docs/AGENTS.md`, provided the length targets and settled rules are respected.
- Which 2 to 3 before/after examples from the existing 3 in `docs/AGENTS.md` best illustrate the prose standard in compact form (and whether to fold the existing provider-introduction note into the practical-substance bullets or omit it since provider-page scope already lives in `docs/maintenance/provider-ports.md`).
- Whether `docs/development-conventions.md` lines 37 and 38 keep two GitHub links (with a verified `#<anchor>` for the docstring section) or combine them into a single GitHub link to `docs/AGENTS.md`.

## Evidence of completion

1. Root `AGENTS.md` is concise (around 30 lines) and contains only the settled purpose/architecture link, `uv` and verification commands plus mirror and `nominal_window_misuse.py` landmines, hard source-fidelity / failure-isolation / evidence-security boundaries, and progressive-disclosure pointers, with `Library boundaries and types`, `Tests` (including `xr.testing`), and `Public API docstrings` removed.
2. `docs/AGENTS.md` is concise (around 55 to 65 lines), preserves the hydrology audience, explicit anti-AI-prose rules (including the em-dash prohibition), practical-consequence framing, 2 to 3 compact before/after examples, and includes the relocated `Public API docstrings` section.
3. `CLAUDE.md` is deleted.
4. `docs/development-conventions.md` uses a valid GitHub URL to `docs/AGENTS.md` (with a verified matching heading anchor if anchored), no stale references to `../AGENTS.md#public-api-docstrings` remain, and `docs/maintenance/provider-ports.md` line 538 still resolves to `docs/AGENTS.md`.
5. `uv run pytest --logic-only tests/test_documentation.py tests/test_reference_contracts.py tests/test_uk_nrfa_documentation.py` passes, and no unrelated files are modified.
