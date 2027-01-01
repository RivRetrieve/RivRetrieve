"""Italy (Lombardy) ARPA Lombardia documentation checks over packaged catalogues."""

from __future__ import annotations

import ast
import re
import socket
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/it_lombardia.md"


def test_it_lombardia_page_prose_and_offline_discovery(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Italy (Lombardy) offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    assert "\u2014" not in page
    assert " -- " not in page
    for forbidden in (
        "minimum_interval_seconds",
        "max_in_flight",
        "1.15 s",
        "2021-present",
        "2021 to present",
    ):
        assert forbidden not in page
    assert (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |" in page
    )
    assert "archive-to-live gap" in page.lower()
    assert "it_piemonte" in page
    assert "it_arpae" in page
    assert "ch_foen" in page
    assert "providers/it_lombardia.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/it_lombardia.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "[`it_lombardia`](providers/it_lombardia.md)" in (ROOT / "docs/station-metadata.md").read_text(
        encoding="utf-8"
    )
    assert (
        "| Italy | [ARPA Lombardia (Servizio IdroNivoMeteoClima)](https://rivretrieve.github.io/providers/it_lombardia/) | `it_lombardia` | 80 | Open (optional API key) |"
        in (ROOT / "README.md").read_text(encoding="utf-8")
    )

    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 2

    for idx, block in enumerate(blocks):
        tree = ast.parse(block)
        fetch_index = next(
            i
            for i, stmt in enumerate(tree.body)
            if isinstance(stmt, ast.Assign)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr == "fetch"
        )
        namespace: dict[str, object] = {}
        exec(
            compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), f"it_lombardia.md:block{idx}", "exec"),
            namespace,
        )
        if idx == 0:
            assert bool(namespace["stage_sel"])
            assert bool(namespace["discharge_sel"])
        else:
            assert bool(namespace["live_sel"])
