# Remediate pypdf Dependabot alert and defer pillow alert

## Outcome and why it matters

Resolve [Dependabot alert 98](https://github.com/RivRetrieve/RivRetrieve/security/dependabot/98) (`pypdf`, [GHSA-vxwm-8m4v-3m2w](https://github.com/advisories/GHSA-vxwm-8m4v-3m2w) / CVE-2026-150312, High) by raising the runtime floor for `pypdf` in `pyproject.toml` and upgrading `pypdf` in `uv.lock` to a patched `7.x` release from public PyPI.

Leave [Dependabot alert 97](https://github.com/RivRetrieve/RivRetrieve/security/dependabot/97) (`pillow`, [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) / CVE-2026-137940, Medium) open until Pillow `13.1.0` is published on PyPI, without dismissing the alert or changing the `dev` dependency group.

`pypdf` is a direct runtime dependency shipped in `src/rivretrieve/_internal/` whose PDF parsing and text-extraction paths are invoked by source-statement verification and catalogue-generation code. Crafted CMap entries in `pypdf < 7.2.0` can trigger excessive memory allocation (`CWE-400` / `CWE-789`). By contrast, `pillow` is only a transitive `dev` dependency pulled in by `matplotlib`, its affected `PIL.ImageMath` code path is unused in this repository, and no patched Pillow release exists on PyPI yet.

This is a standalone vision with no associated GitHub issue.

## Repository facts at authoring time

Inspected at `main` (`201ce84ed94d1fe987110f40a72cb00b695cc5d3`) on 2026-12-23:

- **Alert 98 (`pypdf`, High, runtime direct dependency):**
  - `pyproject.toml` declares `pypdf>=6.19.0` under `[project].dependencies`.
  - `uv.lock` resolves `pypdf==7.1.0` directly under `rivretrieve`.
  - Vulnerable range: `< 7.2.0`. First patched release: `7.2.0`. Latest release on PyPI: `7.4.2` (published 2026-12-19, `requires-python >= 3.10`).
  - Call sites in the repository:
    - `src/rivretrieve/_internal/acquisition_provenance.py` (`PdfReader`)
    - `src/rivretrieve/_internal/providers/bg_nimh/generate_catalogue.py` (`PdfReader`)
    - `tests/test_source_statement_verification.py` (`PdfWriter`), `tests/test_cz_chmi_generate_catalogue.py` (`PdfReader`), and `tests/test_pl_imgw_annual.py` (`PdfReader`)
  - Repository precedent: commit `85b0c6ab` raised published minimums in `pyproject.toml` when patching runtime vulnerabilities so fresh downstream installations cannot resolve vulnerable versions.
- **Alert 97 (`pillow`, Medium, dev-only transitive dependency):**
  - `uv.lock` resolves `pillow==13.0.0` solely via `rivretrieve (group: dev)` -> `matplotlib v3.11.2` -> `pillow v13.0.0`. Neither `rivretrieve` nor `rivretrieve[map]` depends on `pillow`.
  - `matplotlib` is used only in documentation plotting scripts (`docs/scripts/coverage_map.py`, `docs/scripts/camels_example_plot.py`), a documentation example (`docs/examples/camels-us.md`), and two coverage-map tests (`tests/test_coverage_map.py`).
  - `PIL.ImageMath` is not referenced anywhere in the repository.
  - Vulnerable range: `<= 13.0.0`; `13.0.0` is the latest release on PyPI. The upstream fix ([python-pillow/Pillow#10641](https://github.com/python-pillow/Pillow/pull/10641)) was merged on 2026-11-27, and Pillow's `13.1.0` milestone is due 2027-01-02.
- **Lockfile policy:**
  - `.github/workflows/check-lockfile.yml` and `scripts/check_lockfile_sources.py` require `uv.lock` to stay in sync with `pyproject.toml` and forbid non-PyPI sources (`url`, `git`, `path`, `directory`, `editable`); all locked entries must reference `https://pypi.org/simple` and `https://files.pythonhosted.org/`.

## Settled decisions and constraints

- **Raise the declared `pypdf` floor:** Update `pyproject.toml` from `pypdf>=6.19.0` to `pypdf>=7.2.0` (the first patched version) so downstream resolvers cannot select vulnerable `< 7.2.0` releases while avoiding unnecessary over-constraining to a newer patch release.
- **Targeted lockfile upgrade:** Update `uv.lock` via a targeted `pypdf` upgrade (e.g., `uv lock --upgrade-package pypdf --default-index https://pypi.org/simple`) to the latest compatible `7.x` release on public PyPI (`7.4.2` at authoring time). Keep unrelated dependencies unchanged.
- **Preserve public PyPI lockfile invariants:** Both `uv lock --check --default-index https://pypi.org/simple` and `scripts/check_lockfile_sources.py` must pass.
- **Defer Dependabot alert 97 (`pillow`):**
  - Leave alert 97 open on GitHub as the natural reminder to upgrade `pillow` in a follow-up once Pillow `13.1.0` is published on PyPI.
  - Do not dismiss alert 97.
  - Do not pin Pillow from a git revision or non-PyPI URL.
  - Do not remove `matplotlib` from `[dependency-groups].dev` (preserve locked coverage-map tests and docs builds).
- **Preserve existing behavior:** Do not modify application or test code unless upgrading `pypdf` exposes a verified compatibility regression.

## Explicit exclusions

- No package version bump or PyPI release (`0.2.2` is out of scope and handled through the normal release process).
- No unrelated dependency upgrades or lockfile churn.
- No PDF sandboxing, custom parsing limits, or replacement of `pypdf`.
- No changes to provider catalogues, provenance claims, or live acquisition scope.

## Externally observable evidence of success

- `pyproject.toml` declares `pypdf>=7.2.0` (recheck current `pypdf` advisories at implementation time; raise the floor further only if a newer open advisory requires a higher first-patched version).
- `uv.lock` pins `pypdf` to a patched `7.x` release (`>=7.2.0`, currently `7.4.2`) from public PyPI, with no unrelated package changes in the diff.
- Verification passes in the locked environment:
  - `uv sync --frozen --extra map`
  - `uv lock --check --default-index https://pypi.org/simple`
  - `uv run --no-project --python 3.13 python -B scripts/check_lockfile_sources.py`
  - `uv run --frozen ruff format --check`
  - `uv run --frozen ruff check`
  - `uv run --frozen ty check src`
  - `uv run --frozen pytest --logic-only` (which exercises the synthetic `PdfWriter`/`PdfReader` tests in `tests/test_source_statement_verification.py`; the real-PDF tests in `tests/test_source_statement_verification.py`, `tests/test_cz_chmi_generate_catalogue.py`, and `tests/test_pl_imgw_annual.py` carry `governing`/`recorded` markers that require the private `verification-evidence` archive and are optional extra verification when that archive is available locally, not required for public CI)
- After merging to `main`, Dependabot alert 98 is resolved on GitHub while Dependabot alert 97 remains open (awaiting Pillow `13.1.0`).

## Remaining notes and caveats

- Merging the repository fix updates `pyproject.toml` and `uv.lock` on `main`; already-installed developer or user environments still require syncing/upgrading packages, and PyPI consumers receive the updated `pypdf>=7.2.0` floor on the next package release.
- Check `pypdf` release and advisory status immediately before locking in case a newer `7.x` patch release or security advisory has appeared since 2026-12-23.
