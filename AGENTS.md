# Project Instructions

RivRetrieve provides faithful, traceable access to river-gauge data from national hydrology agencies through one consistent shape, harmonising objective identity and physics while leaving source judgement uninterpreted. See [docs/architecture.md](docs/architecture.md) for responsibilities and stage contracts.

## Environment and commands

- Use `uv` exclusively: `uv sync`, `uv run`, `uv add <pkg>`, `uv add --dev <pkg>`.
- Behind an internal or private package mirror, pass `--frozen` for routine `uv sync` and `uv run`, and rewrite `uv.lock` back to public PyPI URLs (`https://pypi.org/simple` and `https://files.pythonhosted.org/`) after dependency changes.
- Source-independent tests: `uv run pytest --logic-only`
- Format: `uv run ruff format`
- Lint: `uv run ruff check --fix`
- Type-check: `uv run ty check src`
- `tests/typecheck/nominal_window_misuse.py` is an intentional negative fixture exercised by engine-contract tests. Do not suppress or fix it.

## Hard boundaries

- **Source fidelity:** Preserve source facts, vocabulary, and unknowns. Never infer source judgement, time zones, temporal support, or defaults, and never invent unpublished hydrological products. Keep null values, absent rows, and failed requests distinct.
- **Failure isolation:** Raise on fatal internal contract errors; caller issue policy must not hide invalid stage output. Retain supported source failures as partial-result issues with identity and reason rather than silently swallowing them or replacing the partial-result model with a blanket crash.
- **Verification evidence and security:** Never weaken mandatory checks or substitute derived data for original evidence; report unavailable mandatory evidence as blocked. Keep controlled source material and credentials out of public repositories, logs, caches, artifacts, and distribution packages.

## Guides

- Provider ports: [docs/maintenance/provider-ports.md](docs/maintenance/provider-ports.md)
- Verification evidence and [private source archive](https://github.com/RivRetrieve/verification-evidence): [docs/maintenance/evidence.md](docs/maintenance/evidence.md)
- Testing strategy: [docs/maintenance/testing.md](docs/maintenance/testing.md)
- Documentation in `docs/` and public API docstrings: [docs/AGENTS.md](docs/AGENTS.md)
