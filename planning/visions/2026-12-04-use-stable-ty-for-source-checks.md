# Use stable ty for source checks

Implementing this vision completes [issue #1206](https://github.com/RivRetrieve/RivRetrieve/issues/1206). RivRetrieve already checks its source with ty, but `uv.lock` selects `0.0.35`. The goal is to run that same check with [stable ty 1.1.0](https://github.com/astral-sh/ty/releases/tag/1.1.0).

Raise the ty development dependency in `pyproject.toml` from `ty>=0.0.35` to `ty>=1.1.0` and update `uv.lock` to select `1.1.0`. Keep the lockfile on public PyPI sources and avoid unrelated dependency upgrades. From the repository root, verify that `uv run --locked ty --version` reports `ty 1.1.0` and that `uv run --locked ty check src` passes. If the new checker reports diagnostics, report them rather than weakening the check to make it pass.

Leave `AGENTS.md` unchanged. Its `uv run ty check src` command follows Astral’s guidance to [run the project’s development dependency](https://docs.astral.sh/ty/installation/) and [check an explicit path](https://docs.astral.sh/ty/exclusions/). Do not change when agents run ty, expand the normal target beyond `src`, or suppress the intentional negative fixture at `tests/typecheck/nominal_window_misuse.py`; the engine-contract tests check it separately.
