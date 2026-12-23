"""Source-only checks for locked and freshly resolved test CI and release gating."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_ci_workflow_covers_locked_and_fresh_environments_with_expected_triggers() -> None:
    workflow = yaml.load((ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    on_config = workflow["on"]
    push_config = on_config["push"]
    assert push_config["branches"] == ["main"]
    assert push_config["paths-ignore"] == ["planning/**"]
    assert "paths" not in push_config
    assert "pull_request" not in on_config
    assert isinstance(on_config["schedule"], list) and len(on_config["schedule"]) == 1
    cron = on_config["schedule"][0]["cron"]
    assert len(cron.split()) == 5
    assert cron.split()[4] != "*"
    assert "workflow_dispatch" in on_config
    assert "workflow_call" in on_config
    assert workflow["permissions"] == {"contents": "read"}

    locked = workflow["jobs"]["locked"]
    assert locked["runs-on"] == "ubuntu-latest"
    locked_steps = locked["steps"]
    locked_python = next(step for step in locked_steps if step.get("run") == "uv python install 3.13")
    locked_sync = next(step for step in locked_steps if step.get("run") == "uv sync --frozen --extra map")
    locked_fmt = next(step for step in locked_steps if step.get("run") == "uv run --frozen ruff format --check")
    locked_lint = next(step for step in locked_steps if step.get("run") == "uv run --frozen ruff check")
    locked_ty = next(step for step in locked_steps if step.get("run") == "uv run --frozen ty check src")
    locked_pytest = next(
        step
        for step in locked_steps
        if step.get("run") == "uv run --frozen pytest --logic-only -n auto --dist worksteal"
    )
    assert locked_steps.index(locked_python) < locked_steps.index(locked_sync)
    for check_step in (locked_fmt, locked_lint, locked_ty, locked_pytest):
        assert locked_steps.index(locked_sync) < locked_steps.index(check_step)

    fresh = workflow["jobs"]["fresh"]
    assert fresh["runs-on"] == "ubuntu-latest"
    fresh_steps = fresh["steps"]
    fresh_python = next(step for step in fresh_steps if step.get("run") == "uv python install 3.13")
    fresh_install = next(step for step in fresh_steps if "uv pip install" in step.get("run", ""))
    fresh_run = fresh_install["run"]
    assert "uv venv" in fresh_run
    assert "${{ runner.temp }}/" in fresh_run
    assert "--default-index https://pypi.org/simple" in fresh_run
    assert '-e ".[map]"' in fresh_run
    assert "--group dev" in fresh_run
    assert "--frozen" not in fresh_run
    assert "uv sync" not in fresh_run
    fresh_pytest = next(
        step
        for step in fresh_steps
        if "/bin/pytest" in step.get("run", "") and "--logic-only -n auto --dist worksteal" in step.get("run", "")
    )
    assert "${{ runner.temp }}/" in fresh_pytest["run"]
    assert "uv run" not in fresh_pytest["run"]
    assert fresh_steps.index(fresh_python) < fresh_steps.index(fresh_install) < fresh_steps.index(fresh_pytest)


def test_release_workflow_gates_publishing_on_test_workflow() -> None:
    release = yaml.load(
        (ROOT / ".github/workflows/publish-pypi.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    jobs = release["jobs"]
    assert jobs["test"]["uses"] == "./.github/workflows/test.yml"
    assert set(jobs["publish-pypi"]["needs"]) == {"test", "build"}
    assert set(jobs["publish-testpypi"]["needs"]) == {"test", "build"}
    assert jobs["deploy-docs"]["needs"] == ["publish-pypi"]
